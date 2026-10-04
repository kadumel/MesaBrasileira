from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("home", "0041_musicarepertorio"),
    ]

    operations = [
        migrations.AddField(
            model_name="musicarepertorio",
            name="bloco",
            field=models.CharField(
                choices=[
                    ("1", "Bloco 1"),
                    ("2", "Bloco 2"),
                    ("3", "Bloco 3"),
                    ("4", "Bloco 4"),
                ],
                default="1",
                max_length=1,
                verbose_name="Bloco",
            ),
        ),
        migrations.AlterModelOptions(
            name="musicarepertorio",
            options={
                "ordering": ["bloco", "nome", "artista"],
                "verbose_name": "Música do repertório",
                "verbose_name_plural": "Repertório",
            },
        ),
    ]
