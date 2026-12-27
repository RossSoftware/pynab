from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("nabd", "0002_alter_config_id")]

    operations = [
        migrations.AddField(
            model_name="config",
            name="microphone_gain",
            field=models.PositiveSmallIntegerField(default=None, null=True),
        ),
    ]
