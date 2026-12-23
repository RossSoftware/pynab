from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("nabweb", "0002_rabbitconfig"),
    ]

    operations = [
        migrations.AddField(
            model_name="rabbitconfig",
            name="warren_id",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="rabbitconfig",
            name="warren_group",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
    ]
