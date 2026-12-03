import json
import unicodedata

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import FileResponse, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET, require_POST

from .constants import INSTAGRAM_URL
from .roda_sambistas import escolher_sambistas_roda, pool_for_frontend
from .cart import cart_count
from .forms import (
    AdicionarCarrinhoForm,
    ContatoForm,
    MarcarPedidoTocadoForm,
    MusicaRepertorioForm,
    PedidoMusicaForm,
    RejeitarPedidoMusicaForm,
    TONS_REPERTORIO,
)
from .models import (
    URL_MAX_LENGTH,
    ConfiguracaoHome,
    Contato,
    EventoDestaque,
    EventoSamba,
    InscricaoPush,
    MotivoRejeicao,
    MusicaRepertorio,
    Patrocinador,
    PedidoMusica,
    Produto,
    SlideHome,
    Historia,
    SobrePagina,
    VideoEvento,
)
from .revista import compor_pagina
from .services.contato_email import enviar_mensagem_contato
from .services.pedido_push import notificar_novo_pedido, vapid_public_key

EQUIPE_GROUP_NAME = getattr(settings, "MESA_BRASILEIRA_EQUIPE_GROUP_NAME", "Equipe")


def nome_publico_utilizador(user) -> str:
    """Nome visível na fila a partir da conta registada."""
    nome = (user.get_full_name() or "").strip()
    if nome:
        return nome[:120]
    if getattr(user, "email", ""):
        return user.email.split("@")[0][:120]
    return (user.get_username() or "Convidado")[:120]


def user_pode_marcar(user):
    """Só a equipa (grupo Equipe, staff ou superuser) gere a fila."""
    if not getattr(user, "is_authenticated", False):
        return False
    if user.is_superuser or user.is_staff:
        return True
    return user.groups.filter(name=EQUIPE_GROUP_NAME).exists()


def user_pode_repertorio(user):
    """Quem inclui e altera o repertório: staff, administrador ou grupo Equipe."""
    return user_pode_marcar(user)


def _pedido_fila_json(pedido: PedidoMusica) -> dict:
    """Payload JSON da fila (ordem e refresh automático)."""
    return {
        "id": pedido.pk,
        "musica": pedido.musica,
        "artista": pedido.artista,
        "pedido_por": pedido.pedido_por,
        "mensagem": pedido.mensagem,
        "observacao_equipe": pedido.observacao_equipe,
        "motivo_rejeicao": pedido.motivo_rejeicao_id,
        "motivo_rejeicao_exibir": pedido.motivo_rejeicao_exibir,
        "marcado_por_exibir": pedido.marcado_por_exibir,
        "tocado": pedido.tocado,
        "rejeitado": pedido.rejeitado,
        "criado_em": pedido.criado_em.isoformat(),
        "tocado_em": pedido.tocado_em.isoformat() if pedido.tocado_em else None,
        "rejeitado_em": pedido.rejeitado_em.isoformat() if pedido.rejeitado_em else None,
        "atualizado_em": pedido.atualizado_em.isoformat(),
    }


def _contagem_em_fila(evento_samba):
    if not evento_samba:
        return 0
    return evento_samba.pedidos.filter(tocado=False, rejeitado=False).count()


def _percentual(parte, total):
    if not total:
        return 0
    return round(parte * 100 / total)


def _total_clientes_cadastrados():
    """Contas públicas (não staff, superuser nem grupo Equipe)."""
    User = get_user_model()
    equipe_ids = User.objects.filter(groups__name=EQUIPE_GROUP_NAME).values("pk")
    return (
        User.objects.filter(is_staff=False, is_superuser=False)
        .exclude(pk__in=equipe_ids)
        .count()
    )


def _estatisticas_admin(evento):
    """Resumo da mesa para a vista de administrador em /pedir-musica/."""
    total_clientes = _total_clientes_cadastrados()
    if not evento:
        return {
            "total_clientes": total_clientes,
            "total_pedidos": 0,
            "pedidos_tocados": 0,
            "pedidos_rejeitados": 0,
            "percentual_tocados": 0,
            "percentual_rejeitados": 0,
            "percentual_em_fila": 0,
        }
    agg = evento.pedidos.aggregate(
        total=Count("id"),
        tocados=Count("id", filter=Q(tocado=True)),
        rejeitados=Count("id", filter=Q(rejeitado=True)),
    )
    total = agg["total"] or 0
    tocados = agg["tocados"] or 0
    rejeitados = agg["rejeitados"] or 0
    em_fila = max(total - tocados - rejeitados, 0)
    return {
        "total_clientes": total_clientes,
        "total_pedidos": total,
        "pedidos_tocados": tocados,
        "pedidos_rejeitados": rejeitados,
        "percentual_tocados": _percentual(tocados, total),
        "percentual_rejeitados": _percentual(rejeitados, total),
        "percentual_em_fila": _percentual(em_fila, total),
    }


def _estado_pedido_utilizador(evento, user):
    pedido = PedidoMusica.pedido_ativo_do_utilizador(evento, user)
    return {
        "ja_tem_pedido_em_fila": pedido is not None,
        "pedido_ativo": _pedido_fila_json(pedido) if pedido else None,
    }


def _mensagem_pedido_duplicado(pedido):
    musica = (pedido.musica if pedido else "").strip()
    if musica:
        return (
            f"Já tem um pedido na fila («{musica}»). "
            "Aguarde a roda tocar ou a mesa tratar esse pedido antes de enviar outro."
        )
    return (
        "Já tem um pedido na fila. "
        "Aguarde a roda tocar ou a mesa tratar esse pedido antes de enviar outro."
    )


def _resposta_pedido_duplicado(request, evento, pedido=None):
    pedido = pedido or PedidoMusica.pedido_ativo_do_utilizador(evento, request.user)
    msg = _mensagem_pedido_duplicado(pedido)
    config = ConfiguracaoHome.get_solo()
    em_fila = _contagem_em_fila(evento)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse(
            {
                "ok": False,
                "ja_tem_pedido_em_fila": True,
                "error": msg,
                "pedido_ativo": _pedido_fila_json(pedido) if pedido else None,
                "total_em_fila": em_fila,
                "limite_em_fila": config.limite_pedidos_em_fila,
                "fila_cheia": em_fila >= config.limite_pedidos_em_fila,
            },
            status=403,
        )
    return HttpResponseRedirect(reverse("home:pedir_musica"))


def _fila_limite_context(evento_samba):
    config = ConfiguracaoHome.get_solo()
    limite = config.limite_pedidos_em_fila
    total_em_fila = _contagem_em_fila(evento_samba)
    return {
        "config_home": config,
        "limite_pedidos_em_fila": limite,
        "total_em_fila": total_em_fila,
        "fila_cheia": bool(evento_samba and total_em_fila >= limite),
    }


def _evento_pedidos_context(user=None):
    evento_samba = (
        EventoSamba.objects.filter(ativo=True, aceita_pedidos=True)
        .order_by("-data")
        .first()
    )
    pedidos = []
    form = None
    if evento_samba:
        pedidos = PedidoMusica.ordenar_para_fila(
            evento_samba.pedidos.select_related("marcado_por", "motivo_rejeicao")
        )[:50]
        form = PedidoMusicaForm()
    return {
        "evento_samba": evento_samba,
        "pedidos": pedidos,
        "form_pedido": form,
        "motivos_rejeicao": MotivoRejeicao.objects.filter(ativo=True),
        **_fila_limite_context(evento_samba),
        **_estado_pedido_utilizador(evento_samba, user),
    }


def index(request):
    produtos_qs = Produto.objects.filter(ativo=True)
    context = {
        "config_home": ConfiguracaoHome.get_solo(),
        "slides_home": SlideHome.objects.filter(ativo=True).select_related("evento"),
        "parceiros": Patrocinador.objects.filter(ativo=True),
        "eventos_destaque": EventoDestaque.objects.filter(ativo=True, destaque=True)[:6],
        "produtos": produtos_qs[:6],
        "total_produtos": produtos_qs.count(),
        "roda_sambistas": escolher_sambistas_roda(),
        "roda_sambista_pool": pool_for_frontend(),
        "nav_active": "home",
    }
    return render(request, "home/index.html", context)


@require_GET
@cache_control(max_age=86400, public=True)
def web_manifest(request):
    """Manifest PWA — nome MB.pt."""
    from django.contrib.staticfiles.finders import find

    path = find("home/manifest.webmanifest")
    if not path:
        return HttpResponse(status=404)
    return FileResponse(
        open(path, "rb"),
        content_type="application/manifest+json",
    )


@require_GET
@cache_control(no_cache=True, must_revalidate=True)
def service_worker(request):
    """Service worker na raiz para scope «/»."""
    from django.contrib.staticfiles.finders import find

    path = find("home/js/sw.js")
    if not path:
        return HttpResponse(status=404)
    response = FileResponse(open(path, "rb"), content_type="application/javascript")
    response["Service-Worker-Allowed"] = "/"
    return response


def pedir_musica(request):
    pode_marcar = user_pode_marcar(request.user)
    context = {
        **_evento_pedidos_context(request.user),
        "pode_marcar": pode_marcar,
        "vapid_public_key": vapid_public_key() if pode_marcar else "",
        "nav_active": "pedidos",
    }
    if pode_marcar:
        context["stats_admin"] = _estatisticas_admin(context.get("evento_samba"))
    return render(request, "home/pedir_musica.html", context)


def eventos(request):
    context = {
        "eventos": EventoDestaque.objects.filter(ativo=True),
        "eventos_samba": EventoSamba.objects.filter(ativo=True),
        "nav_active": "eventos",
    }
    return render(request, "home/eventos.html", context)


def evento_detail(request, pk):
    evento = get_object_or_404(EventoDestaque, pk=pk, ativo=True)
    context = {
        "evento": evento,
        "nav_active": "eventos",
    }
    return render(request, "home/evento_detail.html", context)


def sobre(request):
    context = {
        "sobre_pagina": SobrePagina.get_solo(),
        "nav_active": "sobre",
    }
    return render(request, "home/sobre.html", context)


def historias(request):
    publicadas = Historia.objects.filter(publicada=True)
    capa = publicadas.filter(destaque=True).first() or publicadas.first()
    restantes = publicadas.exclude(pk=capa.pk) if capa else publicadas.none()
    return render(
        request,
        "home/historias.html",
        {
            "capa": capa,
            "restantes": restantes,
            "nav_active": "historias",
        },
    )


def historia_detail(request, slug):
    qs = Historia.objects.all()
    if not user_pode_marcar(request.user):
        qs = qs.filter(publicada=True)
    historia = get_object_or_404(qs, slug=slug)
    return render(
        request,
        "home/historia_detail.html",
        {
            "historia": historia,
            "pagina": compor_pagina(historia.blocos.all()),
            "outras": (
                Historia.objects.filter(publicada=True)
                .exclude(pk=historia.pk)[:3]
            ),
            "nav_active": "historias",
        },
    )


def contato(request):
    config = ConfiguracaoHome.get_solo()
    form = ContatoForm()

    if request.method == "POST":
        form = ContatoForm(request.POST)
        if form.is_valid():
            ok, erro = enviar_mensagem_contato(form.cleaned_data, config)
            if ok:
                messages.success(
                    request,
                    "Mensagem enviada com sucesso. Responderemos em breve.",
                )
                return HttpResponseRedirect(reverse("home:contato"))
            messages.error(
                request,
                "Não foi possível enviar a mensagem. Tente novamente mais tarde.",
            )

    context = {
        "config_home": config,
        "contatos": Contato.objects.filter(ativo=True),
        "form": form,
        "nav_active": "contato",
    }
    return render(request, "home/contato.html", context)


def _eventos_com_videos_queryset():
    return (
        EventoSamba.objects.filter(videos__ativo=True)
        .annotate(
            qtd_videos=Count("videos", filter=Q(videos__ativo=True), distinct=True)
        )
        .filter(qtd_videos__gt=0)
        .distinct()
        .order_by("-data")
    )


def videos(request, evento_pk=None):
    eventos_com_videos = list(_eventos_com_videos_queryset())
    evento_selecionado = None
    videos_lista = VideoEvento.objects.none()
    videos_sem_evento = VideoEvento.objects.filter(
        evento__isnull=True, ativo=True
    ).order_by("ordem", "-criado_em")

    if evento_pk is not None:
        evento_selecionado = get_object_or_404(EventoSamba, pk=evento_pk)
        videos_lista = (
            VideoEvento.objects.filter(evento=evento_selecionado, ativo=True)
            .select_related("evento")
            .order_by("ordem", "-criado_em")
        )
    elif eventos_com_videos:
        evento_selecionado = eventos_com_videos[0]
        videos_lista = (
            VideoEvento.objects.filter(evento=evento_selecionado, ativo=True)
            .select_related("evento")
            .order_by("ordem", "-criado_em")
        )

    context = {
        "config_home": ConfiguracaoHome.get_solo(),
        "eventos_com_videos": eventos_com_videos,
        "evento_selecionado": evento_selecionado,
        "videos": videos_lista,
        "videos_sem_evento": videos_sem_evento,
        "tem_videos": videos_lista.exists() or videos_sem_evento.exists(),
        "nav_active": "videos",
    }
    return render(request, "home/videos.html", context)


def loja(request):
    context = {
        "produtos": Produto.objects.filter(ativo=True).prefetch_related("tamanhos"),
        "nav_active": "loja",
        "cart_count": cart_count(request.session),
    }
    return render(request, "home/loja.html", context)


def produto_detail(request, pk):
    produto = get_object_or_404(
        Produto.objects.prefetch_related("tamanhos"),
        pk=pk,
        ativo=True,
    )
    context = {
        "produto": produto,
        "nav_active": "loja",
        "cart_count": cart_count(request.session),
        "form_carrinho": AdicionarCarrinhoForm(produto=produto),
    }
    return render(request, "home/produto_detail.html", context)


@require_POST
def pedido_musica(request):
    if not request.user.is_authenticated:
        login_url = reverse("home:login")
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {
                    "ok": False,
                    "error": "Inicie sessão com a conta confirmada para pedir uma música.",
                    "login_url": login_url,
                },
                status=403,
            )
        return HttpResponseRedirect(f"{login_url}?next={reverse('home:pedir_musica')}")

    evento_id = request.POST.get("evento_id")
    evento = get_object_or_404(
        EventoSamba,
        pk=evento_id,
        ativo=True,
        aceita_pedidos=True,
    )
    config = ConfiguracaoHome.get_solo()
    pedido_ativo = PedidoMusica.pedido_ativo_do_utilizador(evento, request.user)
    if pedido_ativo:
        return _resposta_pedido_duplicado(request, evento, pedido_ativo)

    em_fila = _contagem_em_fila(evento)
    if em_fila >= config.limite_pedidos_em_fila:
        msg = (
            f"A fila está cheia ({em_fila}/{config.limite_pedidos_em_fila} em espera). "
            "Aguarde a roda tocar mais músicas antes de pedir outra."
        )
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {
                    "ok": False,
                    "fila_cheia": True,
                    "error": msg,
                    "total_em_fila": em_fila,
                    "limite_em_fila": config.limite_pedidos_em_fila,
                },
                status=403,
            )
        return HttpResponseRedirect(reverse("home:pedir_musica"))

    form = PedidoMusicaForm(request.POST)
    if form.is_valid():
        pedido = form.save(commit=False)
        pedido.evento = evento
        pedido.utilizador = request.user
        pedido.pedido_por = nome_publico_utilizador(request.user)
        try:
            with transaction.atomic():
                pedido.save()
        except IntegrityError:
            return _resposta_pedido_duplicado(request, evento)
        transaction.on_commit(
            lambda musica=pedido.musica, artista=pedido.artista, pk=pedido.pk: notificar_novo_pedido(
                musica=musica,
                artista=artista,
                pedido_id=pk,
            )
        )
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {
                    "ok": True,
                    "pedido": _pedido_fila_json(pedido),
                }
            )
        return HttpResponseRedirect(reverse("home:pedir_musica"))

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": False, "errors": form.errors}, status=400)
    return HttpResponseRedirect(reverse("home:pedir_musica"))


@require_POST
@login_required
def marcar_pedido_tocado(request, pk):
    if not user_pode_marcar(request.user):
        raise PermissionDenied
    pedido = get_object_or_404(PedidoMusica, pk=pk)
    if not pedido.em_fila:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {"ok": False, "error": "Este pedido já foi tratado."},
                status=400,
            )
        return HttpResponseRedirect(reverse("home:pedir_musica"))
    form = MarcarPedidoTocadoForm(request.POST)
    if not form.is_valid():
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"ok": False, "errors": form.errors}, status=400)
        return HttpResponseRedirect(reverse("home:pedir_musica"))
    pedido.marcar_tocado(
        form.cleaned_data.get("observacao_equipe", ""),
        user=request.user,
    )
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        pedido.refresh_from_db()
        return JsonResponse(
            {
                "ok": True,
                "pedido": _pedido_fila_json(pedido),
            }
        )
    return HttpResponseRedirect(reverse("home:pedir_musica"))


@require_POST
@login_required
def marcar_pedido_rejeitado(request, pk):
    if not user_pode_marcar(request.user):
        raise PermissionDenied
    pedido = get_object_or_404(PedidoMusica, pk=pk)
    if not pedido.em_fila:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {"ok": False, "error": "Este pedido já foi tratado."},
                status=400,
            )
        return HttpResponseRedirect(reverse("home:pedir_musica"))
    form = RejeitarPedidoMusicaForm(request.POST)
    if not form.is_valid():
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"ok": False, "errors": form.errors}, status=400)
        return HttpResponseRedirect(reverse("home:pedir_musica"))
    try:
        pedido.marcar_rejeitado(
            form.cleaned_data.get("observacao_equipe", ""),
            form.cleaned_data["motivo_rejeicao"],
            user=request.user,
        )
    except ValueError as exc:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {"ok": False, "errors": {"observacao_equipe": [str(exc)]}},
                status=400,
            )
        return HttpResponseRedirect(reverse("home:pedir_musica"))
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        pedido.refresh_from_db()
        return JsonResponse(
            {
                "ok": True,
                "pedido": _pedido_fila_json(pedido),
            }
        )
    return HttpResponseRedirect(reverse("home:pedir_musica"))


@require_GET
def fila_pedidos_json(request, evento_id):
    evento = get_object_or_404(EventoSamba, pk=evento_id, ativo=True)
    config = ConfiguracaoHome.get_solo()
    limite = config.limite_pedidos_em_fila
    total_em_fila = _contagem_em_fila(evento)
    pedidos = PedidoMusica.ordenar_para_fila(
        evento.pedidos.select_related("marcado_por", "motivo_rejeicao")
    )[:50]
    data = [_pedido_fila_json(p) for p in pedidos]
    payload = {
        "pedidos": data,
        "pode_marcar": user_pode_marcar(request.user),
        "limite_em_fila": limite,
        "total_em_fila": total_em_fila,
        "fila_cheia": total_em_fila >= limite,
        **_estado_pedido_utilizador(evento, request.user),
    }
    if payload["pode_marcar"]:
        payload["stats_admin"] = _estatisticas_admin(evento)
    response = JsonResponse(payload)
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    return response


def _payload_inscricao_push(request):
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return None
    endpoint = (data.get("endpoint") or "").strip()
    keys = data.get("keys") or {}
    p256dh = (keys.get("p256dh") or "").strip()
    auth = (keys.get("auth") or "").strip()
    if not endpoint or not p256dh or not auth:
        return None
    return {
        "endpoint": endpoint[:URL_MAX_LENGTH],
        "p256dh": p256dh[:200],
        "auth": auth[:200],
        "user_agent": (request.META.get("HTTP_USER_AGENT") or "")[:300],
    }


@require_POST
@login_required
def push_inscrever(request):
    if not user_pode_marcar(request.user):
        raise PermissionDenied
    payload = _payload_inscricao_push(request)
    if not payload:
        return JsonResponse({"ok": False, "error": "Subscrição inválida."}, status=400)
    InscricaoPush.objects.update_or_create(
        endpoint=payload["endpoint"],
        defaults={
            "user": request.user,
            "p256dh": payload["p256dh"],
            "auth": payload["auth"],
            "user_agent": payload["user_agent"],
        },
    )
    return JsonResponse({"ok": True})


@require_POST
@login_required
def push_desinscrever(request):
    if not user_pode_marcar(request.user):
        raise PermissionDenied
    payload = _payload_inscricao_push(request)
    endpoint = (payload or {}).get("endpoint") or ""
    if not endpoint:
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            data = {}
        endpoint = (data.get("endpoint") or "").strip()
    if endpoint:
        InscricaoPush.objects.filter(endpoint=endpoint, user=request.user).delete()
    else:
        InscricaoPush.objects.filter(user=request.user).delete()
    return JsonResponse({"ok": True})


def _exigir_repertorio(request):
    if not user_pode_repertorio(request.user):
        raise PermissionDenied


_ORDEM_TONS = [
    "C",
    "Cm",
    "C#",
    "C#m",
    "Db",
    "D",
    "Dm",
    "D#",
    "Eb",
    "Ebm",
    "E",
    "Em",
    "F",
    "Fm",
    "F#",
    "F#m",
    "Gb",
    "G",
    "Gm",
    "Ab",
    "Am",
    "A",
    "A#",
    "Bb",
    "Bbm",
    "B",
    "Bm",
]


def _ordenar_tons(tons):
    ordem = {tom: indice for indice, tom in enumerate(_ORDEM_TONS)}
    return sorted(tons, key=lambda tom: (ordem.get(tom, len(_ORDEM_TONS)), tom))


def _sem_acento(valor):
    texto = unicodedata.normalize("NFD", valor or "")
    return "".join(c for c in texto if unicodedata.category(c) != "Mn").casefold()


def _musica_coincide(musica, q):
    if not q:
        return True
    bloco = " ".join(
        [
            musica.nome,
            musica.artista,
            musica.compositores,
            musica.tom,
            musica.inicio,
            musica.get_bloco_display(),
        ]
    )
    return _sem_acento(q) in _sem_acento(bloco)


def _musica_repertorio_json(musica, pode_gerir=False):
    dados = {
        "id": musica.pk,
        "nome": musica.nome,
        "bloco": musica.bloco,
        "blocoLabel": musica.get_bloco_display(),
        "artista": musica.artista,
        "compositores": musica.compositores,
        "tom": musica.tom,
        "inicio": musica.inicio,
    }
    if pode_gerir:
        dados["editarUrl"] = reverse("home:repertorio_editar", args=[musica.pk])
        dados["apagarUrl"] = reverse("home:repertorio_apagar", args=[musica.pk])
    return dados


def repertorio(request):
    pode_gerir = user_pode_repertorio(request.user)
    q = (request.GET.get("q") or "").strip()
    bloco_ativo = (request.GET.get("bloco") or "").strip()
    if bloco_ativo not in dict(MusicaRepertorio.BLOCOS):
        bloco_ativo = ""
    musicas = list(MusicaRepertorio.objects.all())
    escopo = [m for m in musicas if not bloco_ativo or m.bloco == bloco_ativo]
    tons = _ordenar_tons({m.tom for m in escopo if m.tom})
    tom_ativo = (request.GET.get("tom") or "").strip()
    if tom_ativo not in tons:
        tom_ativo = ""
    visiveis = 0
    for musica in musicas:
        musica.na_procura = (
            _musica_coincide(musica, q)
            and (not bloco_ativo or musica.bloco == bloco_ativo)
            and (not tom_ativo or musica.tom == tom_ativo)
        )
        if musica.na_procura:
            visiveis += 1
    grupos = []
    for codigo, nome in MusicaRepertorio.BLOCOS:
        do_bloco = [m for m in musicas if m.bloco == codigo]
        if not do_bloco:
            continue
        grupos.append(
            {
                "codigo": codigo,
                "nome": nome,
                "musicas": do_bloco,
                "visiveis": sum(1 for m in do_bloco if m.na_procura),
            }
        )
    return render(
        request,
        "home/repertorio.html",
        {
            "musicas": musicas,
            "grupos": grupos,
            "blocos": MusicaRepertorio.BLOCOS,
            "bloco_ativo": bloco_ativo,
            "tons": tons,
            "tom_ativo": tom_ativo,
            "musicas_json": [_musica_repertorio_json(m, pode_gerir) for m in musicas],
            "q": q,
            "total_visivel": visiveis,
            "nav_active": "repertorio",
        },
    )


@login_required
def repertorio_criar(request):
    _exigir_repertorio(request)
    form = MusicaRepertorioForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Música adicionada ao repertório.")
        return redirect("home:repertorio")
    return render(
        request,
        "home/repertorio_form.html",
        {
            "form": form,
            "tons": TONS_REPERTORIO,
            "titulo_form": "Nova música",
            "nav_active": "repertorio",
        },
    )


@login_required
def repertorio_editar(request, pk):
    _exigir_repertorio(request)
    musica = get_object_or_404(MusicaRepertorio, pk=pk)
    form = MusicaRepertorioForm(request.POST or None, instance=musica)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Música atualizada.")
        return redirect("home:repertorio")
    return render(
        request,
        "home/repertorio_form.html",
        {
            "form": form,
            "musica": musica,
            "tons": TONS_REPERTORIO,
            "titulo_form": "Editar música",
            "nav_active": "repertorio",
        },
    )


@login_required
@require_POST
def repertorio_apagar(request, pk):
    _exigir_repertorio(request)
    musica = get_object_or_404(MusicaRepertorio, pk=pk)
    nome = musica.nome
    musica.delete()
    messages.success(request, f"«{nome}» saiu do repertório.")
    return redirect("home:repertorio")
