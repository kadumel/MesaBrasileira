from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("home", "0040_unico_pedido_ativo_por_utilizador"),
    ]

    operations = [
        migrations.CreateModel(
            name="MusicaRepertorio",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "nome",
                    models.CharField(max_length=200, verbose_name="Nome da música"),
                ),
                (
                    "artista",
                    models.CharField(
                        help_text="Intérprete.",
                        max_length=200,
                        verbose_name="Artista",
                    ),
                ),
                (
                    "compositores",
                    models.CharField(
                        blank=True,
                        max_length=300,
                        verbose_name="Compositores",
                    ),
                ),
                (
                    "tom",
                    models.CharField(
                        help_text="Tom em que a roda toca. Ex.: Dm, Bb.",
                        max_length=20,
                        verbose_name="Tom",
                    ),
                ),
                (
                    "inicio",
                    models.TextField(
                        blank=True,
                        help_text="Primeiros versos ou a entrada, para consultar na roda.",
                        verbose_name="Começo da música",
                    ),
                ),
                ("criado_em", models.DateTimeField(auto_now_add=True)),
                ("atualizado_em", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Música do repertório",
                "verbose_name_plural": "Repertório",
                "ordering": ["nome", "artista"],
            },
        ),
    ]
