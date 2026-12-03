import django.core.validators
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("home", "0044_historia_imagem_chamada"),
    ]

    operations = [
        migrations.CreateModel(
            name="FaixaSamba",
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
                    "titulo",
                    models.CharField(
                        blank=True,
                        help_text="Opcional. Aparece junto ao botão de play.",
                        max_length=120,
                        verbose_name="Título",
                    ),
                ),
                (
                    "arquivo",
                    models.FileField(
                        help_text="As faixas ativas tocam por ordem e, no fim da última, voltam à primeira.",
                        upload_to="home/roda/audio/",
                        validators=[
                            django.core.validators.FileExtensionValidator(
                                allowed_extensions=["mp3"]
                            )
                        ],
                        verbose_name="Ficheiro MP3",
                    ),
                ),
                (
                    "ordem",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Menor número toca primeiro.",
                        verbose_name="Ordem",
                    ),
                ),
                ("ativo", models.BooleanField(default=True, verbose_name="Ativa")),
                (
                    "configuracao",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="faixas",
                        to="home.configuracaohome",
                        verbose_name="Configuração",
                    ),
                ),
            ],
            options={
                "verbose_name": "Faixa da roda",
                "verbose_name_plural": "Faixas da roda",
                "ordering": ["ordem", "id"],
            },
        ),
        migrations.AlterField(
            model_name="configuracaohome",
            name="audio_roda",
            field=models.FileField(
                blank=True,
                help_text="Usado só quando não há faixas ativas na lista «Faixas da roda». Se vazio, e também não houver faixas, usa o ficheiro padrão do site. Gravado no volume MEDIA_ROOT (Railway).",
                null=True,
                upload_to="home/roda/audio/",
                validators=[
                    django.core.validators.FileExtensionValidator(
                        allowed_extensions=["mp3"]
                    )
                ],
                verbose_name="Samba da página inicial (MP3)",
            ),
        ),
    ]
