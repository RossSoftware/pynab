from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("nabweb", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="RabbitConfig",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "name",
                    models.CharField(blank=True, default="", max_length=64),
                ),
            ],
        ),
    ]
