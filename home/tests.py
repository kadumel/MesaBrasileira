from unittest.mock import patch
import io
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from home.models import (
    BlocoHistoria,
    ConfiguracaoHome,
    EventoSamba,
    FaixaSamba,
    Historia,
    InscricaoPush,
    MotivoRejeicao,
    MusicaRepertorio,
    PedidoMusica,
)
from home.revista import compor_pagina
from home.services.pedido_push import _corpo_pedido, _instancia_vapid, gerar_par_vapid


class PedidoPushTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username="mesa",
            password="senha-teste",
            is_staff=True,
        )
        grupo, _ = Group.objects.get_or_create(name="Equipe")
        self.user.groups.add(grupo)
        self.publico = User.objects.create_user(
            username="publico@example.com",
            email="publico@example.com",
            password="senha-teste",
            first_name="Daniel",
        )
        self.evento = EventoSamba.objects.create(
            titulo="Roda de teste",
            data=timezone.now(),
            local="Lisboa",
            ativo=True,
            aceita_pedidos=True,
        )
        self.payload = {
            "endpoint": "https://push.example/sub/abc",
            "keys": {"p256dh": "chave-p256dh", "auth": "chave-auth"},
        }

    def test_corpo_pedido_inclui_musica_e_artista(self):
        self.assertEqual(
            _corpo_pedido("Chega de saudade", "Tom Jobim"),
            "Chega de saudade — Tom Jobim",
        )
        self.assertEqual(_corpo_pedido("Canto de Ossanha", ""), "Canto de Ossanha")

    def test_par_vapid_compativel_com_pywebpush(self):
        public, private = gerar_par_vapid()
        self.assertGreater(len(public), 80)
        vapid = _instancia_vapid(private)
        self.assertTrue(hasattr(vapid, "sign"))

    def test_inscrever_exige_login(self):
        res = self.client.post(
            reverse("home:push_inscrever"),
            data=json.dumps(self.payload),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 302)

    def test_equipa_inscreve_e_desinscreve(self):
        self.client.force_login(self.user)
        res = self.client.post(
            reverse("home:push_inscrever"),
            data=json.dumps(self.payload),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(
            InscricaoPush.objects.filter(
                user=self.user,
                endpoint=self.payload["endpoint"],
            ).exists()
        )

        res = self.client.post(
            reverse("home:push_desinscrever"),
            data=json.dumps(self.payload),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(
            InscricaoPush.objects.filter(endpoint=self.payload["endpoint"]).exists()
        )

    def test_pedido_anonimo_e_recusado(self):
        res = self.client.post(
            reverse("home:pedido_musica"),
            {
                "evento_id": self.evento.pk,
                "musica": "O Mesa Chegou",
                "artista": "Mesa Brasileira",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(res.status_code, 403)

    @patch("home.views.notificar_novo_pedido")
    def test_novo_pedido_dispara_aviso_com_musica_e_artista(self, mock_push):
        self.client.force_login(self.publico)
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(
                reverse("home:pedido_musica"),
                {
                    "evento_id": self.evento.pk,
                    "musica": "O Mesa Chegou",
                    "artista": "Mesa Brasileira",
                },
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["ok"])
        mock_push.assert_called_once_with(
            musica="O Mesa Chegou",
            artista="Mesa Brasileira",
            pedido_id=res.json()["pedido"]["id"],
        )



class CadastroUtilizadorTests(TestCase):
    def test_cadastro_cria_utilizador_inactivo_e_envia_email(self):
        res = self.client.post(
            reverse("home:cadastro"),
            {
                "nome": "Maria Samba",
                "email": "maria@example.com",
                "password1": "senha-segura-123",
                "password2": "senha-segura-123",
            },
        )
        self.assertEqual(res.status_code, 302)
        User = get_user_model()
        user = User.objects.get(email="maria@example.com")
        self.assertFalse(user.is_active)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Confirme", mail.outbox[0].subject)
        from home.models import PerfilUtilizador

        perfil = PerfilUtilizador.objects.get(user=user)
        self.assertFalse(perfil.aceita_emails_promocionais)

    def test_cadastro_guarda_opt_in_promocional(self):
        res = self.client.post(
            reverse("home:cadastro"),
            {
                "nome": "Ana",
                "email": "ana@example.com",
                "password1": "senha-segura-123",
                "password2": "senha-segura-123",
                "aceita_emails_promocionais": "on",
            },
        )
        self.assertEqual(res.status_code, 302)
        from home.models import PerfilUtilizador

        perfil = PerfilUtilizador.objects.get(user__email="ana@example.com")
        self.assertTrue(perfil.aceita_emails_promocionais)

    def test_confirmar_email_activa_conta(self):
        from home.models import CadastroEmailToken

        self.client.post(
            reverse("home:cadastro"),
            {
                "nome": "Joao",
                "email": "joao@example.com",
                "password1": "senha-segura-123",
                "password2": "senha-segura-123",
            },
        )
        token = CadastroEmailToken.objects.get(user__email="joao@example.com")
        res = self.client.get(
            reverse("home:confirmar_cadastro", kwargs={"token": token.token})
        )
        self.assertEqual(res.status_code, 302)
        User = get_user_model()
        user = User.objects.get(email="joao@example.com")
        self.assertTrue(user.is_active)


class PedidoMusicaLimitePorUtilizadorTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.publico = User.objects.create_user(
            username="ouvinte@example.com",
            email="ouvinte@example.com",
            password="senha-teste",
            first_name="Rita",
        )
        self.outro = User.objects.create_user(
            username="outro@example.com",
            email="outro@example.com",
            password="senha-teste",
            first_name="Leo",
        )
        self.evento = EventoSamba.objects.create(
            titulo="Roda limite",
            data=timezone.now(),
            local="Lisboa",
            ativo=True,
            aceita_pedidos=True,
        )

    def _pedir(self, musica):
        return self.client.post(
            reverse("home:pedido_musica"),
            {
                "evento_id": self.evento.pk,
                "musica": musica,
                "artista": "Beth Carvalho",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

    def test_segundo_pedido_ativo_e_recusado(self):
        self.client.force_login(self.publico)
        primeiro = self._pedir("Coisinha do Pai")
        self.assertEqual(primeiro.status_code, 200)
        self.assertTrue(primeiro.json()["ok"])

        segundo = self._pedir("Andança")
        self.assertEqual(segundo.status_code, 403)
        data = segundo.json()
        self.assertFalse(data["ok"])
        self.assertTrue(data["ja_tem_pedido_em_fila"])
        self.assertEqual(
            PedidoMusica.objects.filter(
                utilizador=self.publico, tocado=False, rejeitado=False
            ).count(),
            1,
        )

    def test_outro_utilizador_pode_pedir_em_paralelo(self):
        self.client.force_login(self.publico)
        self.assertEqual(self._pedir("Coisinha do Pai").status_code, 200)
        self.client.force_login(self.outro)
        res = self._pedir("Andança")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["ok"])

    def test_pode_pedir_de_novo_depois_de_tocado(self):
        self.client.force_login(self.publico)
        self.assertEqual(self._pedir("Coisinha do Pai").status_code, 200)
        pedido = PedidoMusica.objects.get(utilizador=self.publico, tocado=False)
        pedido.marcar_tocado()
        res = self._pedir("Andança")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["ok"])
        self.assertEqual(
            PedidoMusica.objects.filter(utilizador=self.publico).count(),
            2,
        )


class EquipeStatsPedirMusicaTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(
            username="mesa",
            password="senha-teste",
            is_staff=True,
        )
        grupo, _ = Group.objects.get_or_create(name="Equipe")
        self.admin.groups.add(grupo)
        self.publico = User.objects.create_user(
            username="publico@example.com",
            email="publico@example.com",
            password="senha-teste",
            first_name="Daniel",
        )
        self.outro = User.objects.create_user(
            username="outro@example.com",
            email="outro@example.com",
            password="senha-teste",
            first_name="Leo",
        )
        self.evento = EventoSamba.objects.create(
            titulo="Roda stats",
            data=timezone.now(),
            local="Lisboa",
            ativo=True,
            aceita_pedidos=True,
        )
        motivo = MotivoRejeicao.objects.create(nome="Já tocámos", ordem=1)
        PedidoMusica.objects.create(
            evento=self.evento,
            musica="Coisinha do Pai",
            pedido_por="Daniel",
            utilizador=self.publico,
            tocado=True,
        )
        PedidoMusica.objects.create(
            evento=self.evento,
            musica="Andança",
            pedido_por="Leo",
            utilizador=self.outro,
            rejeitado=True,
            motivo_rejeicao=motivo,
        )
        PedidoMusica.objects.create(
            evento=self.evento,
            musica="Canto de Ossanha",
            pedido_por="Daniel",
            utilizador=self.publico,
        )

    def test_publico_nao_ve_cards(self):
        self.client.force_login(self.publico)
        res = self.client.get(reverse("home:pedir_musica"))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, "Clientes cadastrados")
        self.assertNotContains(res, 'id="equipe-stats"')

    def test_admin_ve_cards_com_numeros(self):
        self.client.force_login(self.admin)
        res = self.client.get(reverse("home:pedir_musica"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Clientes cadastrados")
        self.assertContains(res, "Total de pedidos")
        self.assertContains(res, "Pedidos tocados")
        self.assertContains(res, "Pedidos rejeitados")
        self.assertContains(res, "Percentual tocados")
        self.assertEqual(res.context["stats_admin"]["total_clientes"], 2)
        self.assertEqual(res.context["stats_admin"]["total_pedidos"], 3)
        self.assertEqual(res.context["stats_admin"]["pedidos_tocados"], 1)
        self.assertEqual(res.context["stats_admin"]["pedidos_rejeitados"], 1)
        self.assertEqual(res.context["stats_admin"]["percentual_tocados"], 33)
        self.assertEqual(res.context["stats_admin"]["percentual_rejeitados"], 33)

    def test_json_fila_inclui_stats_so_para_equipa(self):
        url = reverse("home:fila_pedidos", args=[self.evento.pk])
        publico = self.client.get(url)
        self.assertEqual(publico.status_code, 200)
        self.assertNotIn("stats_admin", publico.json())

        self.client.force_login(self.admin)
        admin = self.client.get(url)
        self.assertEqual(admin.status_code, 200)
        stats = admin.json()["stats_admin"]
        self.assertEqual(stats["total_clientes"], 2)
        self.assertEqual(stats["total_pedidos"], 3)
        self.assertEqual(stats["pedidos_tocados"], 1)
        self.assertEqual(stats["pedidos_rejeitados"], 1)
        self.assertEqual(stats["percentual_tocados"], 33)


class RepertorioTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user(
            username="staff-roda",
            password="senha-teste",
            is_staff=True,
        )
        self.admin = User.objects.create_user(
            username="admin-roda",
            password="senha-teste",
            is_superuser=True,
        )
        self.equipe = User.objects.create_user(
            username="equipe-roda",
            password="senha-teste",
        )
        grupo, _ = Group.objects.get_or_create(name="Equipe")
        self.equipe.groups.add(grupo)
        self.publico = User.objects.create_user(
            username="publico-rep@example.com",
            email="publico-rep@example.com",
            password="senha-teste",
        )
        self.musica = MusicaRepertorio.objects.create(
            nome="Aquarela",
            artista="Toquinho",
            compositores="Toquinho, Vinicius de Moraes",
            tom="D",
            inicio="Numa folha qualquer eu desenho um sol amarelo",
        )

    def test_anonimo_so_le(self):
        res = self.client.get(reverse("home:repertorio"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Aquarela")
        self.assertNotContains(res, "Nova música")
        self.assertNotContains(res, 'id="rep-dialog-editar"')
        self.assertNotContains(res, 'id="rep-apagar-form"')
        inicio = self.client.get(reverse("home:index"))
        self.assertContains(inicio, reverse("home:repertorio"))

    def test_publico_so_le(self):
        self.client.force_login(self.publico)
        res = self.client.get(reverse("home:repertorio"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Aquarela")
        self.assertNotContains(res, "Nova música")
        self.assertNotContains(res, "repertorio/nova")
        inicio = self.client.get(reverse("home:index"))
        self.assertContains(inicio, reverse("home:repertorio"))

    def test_staff_ve_lista_compacta_e_atalho_no_menu(self):
        self.client.force_login(self.staff)
        res = self.client.get(reverse("home:repertorio"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Aquarela")
        self.assertContains(res, "Toquinho")
        self.assertContains(res, "Bloco 1")
        self.assertContains(res, ">D<")
        self.assertContains(res, 'id="rep-dialog"')
        self.assertContains(res, "Numa folha qualquer")
        self.assertContains(res, reverse("home:repertorio"))
        self.assertContains(res, "Nova música")
        self.assertContains(res, 'id="rep-dialog-editar"')
        self.assertContains(res, 'id="rep-apagar-form"')

    def test_admin_e_equipe_entram(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("home:repertorio")).status_code, 200)
        self.client.force_login(self.equipe)
        self.assertEqual(self.client.get(reverse("home:repertorio")).status_code, 200)

    def test_procura_ignora_acentos(self):
        self.client.force_login(self.staff)
        res = self.client.get(reverse("home:repertorio"), {"q": "aquarela"})
        self.assertContains(res, "Aquarela")
        self.assertContains(res, 'id="rep-vazio-filtro" hidden')
        vazia = self.client.get(reverse("home:repertorio"), {"q": "inexistente"})
        self.assertContains(vazia, 'data-bloco="1" data-tom="D" hidden')
        self.assertContains(vazia, f'data-rep-id="{self.musica.pk}"')
        self.assertContains(vazia, "Nenhuma música com essa procura.")
        self.assertNotContains(vazia, 'id="rep-vazio-filtro" hidden')

    def test_filtra_por_bloco(self):
        MusicaRepertorio.objects.create(
            bloco="2",
            nome="Wave",
            artista="Tom Jobim",
            tom="C",
        )
        self.client.force_login(self.staff)
        res = self.client.get(reverse("home:repertorio"), {"bloco": "2"})
        self.assertContains(res, "Wave")
        self.assertContains(res, 'data-bloco-grupo="1" hidden')
        self.assertContains(res, 'data-bloco-grupo="2"')
        self.assertNotContains(res, 'data-bloco-grupo="2" hidden')
        self.assertContains(res, 'data-tom-filtro="C"')
        self.assertNotContains(res, 'data-tom-filtro="D"')

    def test_filtra_por_tom_dentro_do_bloco(self):
        MusicaRepertorio.objects.create(
            bloco="1",
            nome="Andança",
            artista="Beth Carvalho",
            tom="Dm",
        )
        self.client.force_login(self.staff)
        res = self.client.get(reverse("home:repertorio"), {"bloco": "1", "tom": "D"})
        self.assertContains(res, "Aquarela")
        self.assertContains(res, 'data-tom="Dm" hidden')
        self.assertContains(res, 'data-tom-filtro="Dm"')
        self.assertContains(res, 'data-tom-filtro="D"')

    def test_staff_cria_edita_e_apaga(self):
        self.client.force_login(self.staff)
        criar = self.client.post(
            reverse("home:repertorio_criar"),
            {
                "bloco": "2",
                "nome": "  O que será  ",
                "artista": "Chico Buarque",
                "compositores": "Chico Buarque",
                "tom": "Am",
                "inicio": "O que será que será",
            },
        )
        self.assertRedirects(criar, reverse("home:repertorio"))
        musica = MusicaRepertorio.objects.get(nome="O que será")
        self.assertEqual(musica.artista, "Chico Buarque")
        self.assertEqual(musica.tom, "Am")
        self.assertEqual(musica.bloco, "2")

        editar = self.client.post(
            reverse("home:repertorio_editar", args=[musica.pk]),
            {
                "bloco": "3",
                "nome": "O que será",
                "artista": "Chico Buarque",
                "compositores": "Chico Buarque",
                "tom": "Em",
                "inicio": "Que será que será",
            },
        )
        self.assertRedirects(editar, reverse("home:repertorio"))
        musica.refresh_from_db()
        self.assertEqual(musica.tom, "Em")
        self.assertEqual(musica.bloco, "3")

        apagar = self.client.post(reverse("home:repertorio_apagar", args=[musica.pk]))
        self.assertRedirects(apagar, reverse("home:repertorio"))
        self.assertFalse(MusicaRepertorio.objects.filter(pk=musica.pk).exists())

    def test_publico_nao_cria(self):
        self.client.force_login(self.publico)
        res = self.client.post(
            reverse("home:repertorio_criar"),
            {
                "bloco": "1",
                "nome": "Segredo",
                "artista": "Alguém",
                "tom": "C",
            },
        )
        self.assertEqual(res.status_code, 403)
        self.assertFalse(MusicaRepertorio.objects.filter(nome="Segredo").exists())

    def test_publico_nao_edita_nem_apaga(self):
        self.client.force_login(self.publico)
        editar = self.client.post(
            reverse("home:repertorio_editar", args=[self.musica.pk]),
            {
                "bloco": "1",
                "nome": "Aquarela",
                "artista": "Outro",
                "tom": "C",
            },
        )
        self.assertEqual(editar.status_code, 403)
        self.musica.refresh_from_db()
        self.assertEqual(self.musica.artista, "Toquinho")
        apagar = self.client.post(reverse("home:repertorio_apagar", args=[self.musica.pk]))
        self.assertEqual(apagar.status_code, 403)
        self.assertTrue(MusicaRepertorio.objects.filter(pk=self.musica.pk).exists())

    def test_visitante_nao_cria(self):
        res = self.client.post(
            reverse("home:repertorio_criar"),
            {
                "bloco": "1",
                "nome": "Segredo",
                "artista": "Alguém",
                "tom": "C",
            },
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/accounts/login/", res.url)
        self.assertFalse(MusicaRepertorio.objects.filter(nome="Segredo").exists())


def _png(nome="foto.png"):
    buf = io.BytesIO()
    Image.new("RGB", (12, 8), (75, 54, 33)).save(buf, format="PNG")
    return SimpleUploadedFile(nome, buf.getvalue(), content_type="image/png")


class HistoriaRevistaTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user(
            username="redacao",
            password="senha-teste",
            is_staff=True,
        )

    def test_slug_unico_a_partir_do_titulo(self):
        primeira = Historia.objects.create(titulo="Canto de Ossanha")
        segunda = Historia.objects.create(titulo="Canto de Ossanha")
        self.assertEqual(primeira.slug, "canto-de-ossanha")
        self.assertTrue(segunda.slug.startswith("canto-de-ossanha-"))
        self.assertNotEqual(primeira.slug, segunda.slug)

    def test_foto_lateral_abraca_os_textos_seguintes(self):
        historia = Historia.objects.create(titulo="Na mesa", publicada=True)
        BlocoHistoria.objects.create(
            historia=historia,
            ordem=1,
            tipo=BlocoHistoria.IMAGEM,
            posicao=BlocoHistoria.ESQUERDA,
            largura=BlocoHistoria.MEDIA,
            imagem=_png(),
            legenda="A roda",
        )
        primeiro = BlocoHistoria.objects.create(
            historia=historia,
            ordem=2,
            tipo=BlocoHistoria.TEXTO,
            texto="O samba chegou primeiro.",
        )
        segundo = BlocoHistoria.objects.create(
            historia=historia,
            ordem=3,
            tipo=BlocoHistoria.TEXTO,
            texto="Depois veio o refrão.",
        )
        BlocoHistoria.objects.create(
            historia=historia,
            ordem=4,
            tipo=BlocoHistoria.CITACAO,
            texto="Quem canta, fica.",
        )
        pagina = compor_pagina(historia.blocos.all())
        self.assertEqual([item["kind"] for item in pagina], ["lado", "citacao"])
        self.assertEqual(pagina[0]["textos"], [primeiro, segundo])
        self.assertFalse(pagina[0]["abrir"])

    def test_revista_so_mostra_publicadas(self):
        Historia.objects.create(
            titulo="Publicada na rua",
            publicada=True,
            resumo="Uma história aberta.",
            destaque=True,
        )
        Historia.objects.create(titulo="Ainda no rascunho", publicada=False)
        res = self.client.get(reverse("home:historias"))
        self.assertContains(res, "Publicada na rua")
        self.assertNotContains(res, "Ainda no rascunho")

    def test_rascunho_so_para_a_equipa(self):
        historia = Historia.objects.create(titulo="Ainda não", publicada=False)
        url = reverse("home:historia_detail", args=[historia.slug])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.staff)
        res = self.client.get(url)
        self.assertContains(res, "Rascunho")
        self.assertContains(res, "Ainda não")

    def test_pagina_marca_a_posicao_da_foto(self):
        historia = Historia.objects.create(
            titulo="O pandeiro",
            publicada=True,
            capa=_png("capa.png"),
            capa_posicao=Historia.CAPA_SANGRIA,
        )
        BlocoHistoria.objects.create(
            historia=historia,
            ordem=1,
            tipo=BlocoHistoria.IMAGEM,
            posicao=BlocoHistoria.DIREITA,
            largura=BlocoHistoria.GRANDE,
            imagem=_png("lado.png"),
        )
        BlocoHistoria.objects.create(
            historia=historia,
            ordem=2,
            tipo=BlocoHistoria.TEXTO,
            texto="A primeira batida abre a roda.",
        )
        res = self.client.get(historia.get_absolute_url())
        self.assertContains(res, "revista-foto--sangria")
        self.assertContains(res, "revista-foto--direita")
        self.assertContains(res, "revista-foto--grande")
        self.assertContains(res, "revista-texto--abrir")

    def test_chamada_na_lista_e_abertura_no_detalhe(self):
        historia = Historia.objects.create(
            titulo="Duas fotos",
            publicada=True,
            destaque=True,
            capa=_png("abertura.png"),
            chamada=_png("chamada.png"),
        )
        lista = self.client.get(reverse("home:historias"))
        self.assertContains(lista, "chamada")
        self.assertNotContains(lista, "abertura")
        detalhe = self.client.get(historia.get_absolute_url())
        self.assertContains(detalhe, "abertura")
        self.assertNotContains(detalhe, "chamada")


class ContaNavTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username="ana@example.com",
            email="ana@example.com",
            password="senha-teste",
            first_name="Ana",
        )

    def test_anonimo_ve_entrar_sem_instagram_na_barra(self):
        res = self.client.get(reverse("home:index"))
        self.assertContains(res, "Entrar")
        self.assertNotContains(
            res, 'class="btn btn-ghost btn-sm" target="_blank" rel="noopener">Instagram'
        )
        self.assertNotContains(res, "nav-account-menu")

    def test_autenticado_ve_menu_da_conta(self):
        self.client.force_login(self.user)
        res = self.client.get(reverse("home:index"))
        self.assertContains(res, "Ana")
        self.assertContains(res, "nav-account-menu")
        self.assertContains(res, "Alterar senha")
        self.assertContains(res, reverse("home:alterar_senha"))
        self.assertContains(res, "Instagram")
        self.assertContains(res, 'role="menuitem">Sair')
        self.assertNotContains(res, 'class="btn btn-ghost btn-sm">Sair')
        self.assertNotContains(
            res, 'class="btn btn-ghost btn-sm" target="_blank" rel="noopener">Instagram'
        )

    def test_alterar_senha_exige_login(self):
        res = self.client.get(reverse("home:alterar_senha"))
        self.assertEqual(res.status_code, 302)
        self.assertIn("/accounts/login/", res.url)

    def test_alterar_senha(self):
        self.client.force_login(self.user)
        url = reverse("home:alterar_senha")
        pagina = self.client.get(url)
        self.assertEqual(pagina.status_code, 200)
        self.assertContains(pagina, "Ana")
        res = self.client.post(
            url,
            {
                "old_password": "senha-teste",
                "new_password1": "nova-senha-123",
                "new_password2": "nova-senha-123",
            },
        )
        self.assertRedirects(res, reverse("home:index"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("nova-senha-123"))


class FaixasSambaTests(TestCase):
    def test_faixas_ativas_entram_por_ordem(self):
        config = ConfiguracaoHome.get_solo()
        FaixaSamba.objects.create(
            configuracao=config,
            titulo="Segunda",
            arquivo=SimpleUploadedFile("segunda.mp3", b"b"),
            ordem=2,
        )
        FaixaSamba.objects.create(
            configuracao=config,
            titulo="",
            arquivo=SimpleUploadedFile("primeira.mp3", b"a"),
            ordem=1,
        )
        FaixaSamba.objects.create(
            configuracao=config,
            titulo="Oculta",
            arquivo=SimpleUploadedFile("oculta.mp3", b"c"),
            ordem=0,
            ativo=False,
        )

        titulos = [item["titulo"] for item in config.faixas_para_reproducao()]
        self.assertEqual(titulos, ["Faixa 1", "Segunda"])

        res = self.client.get(reverse("home:index"))
        self.assertContains(res, "Segunda")
        self.assertNotContains(res, "Oculta")
        self.assertNotContains(res, "autoplay")
        self.assertContains(res, "data-site-audio-prev")
        self.assertContains(res, "Lista de músicas")
        self.assertContains(res, "Em sequência")

    def test_sem_faixas_usa_o_samba_padrao(self):
        config = ConfiguracaoHome.get_solo()
        faixas = config.faixas_para_reproducao()
        self.assertEqual(len(faixas), 1)
        self.assertTrue(faixas[0]["src"].endswith("o-mesa-chegou.mp3"))

