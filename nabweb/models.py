from django.db import models

from nabcommon.singleton_model import SingletonModel


class RabbitConfig(SingletonModel):
    name = models.CharField(max_length=64, blank=True, default="")
    warren_id = models.CharField(max_length=32, blank=True, default="")
    warren_group = models.CharField(max_length=32, blank=True, default="")


class WarrenMember(models.Model):
    identity = models.CharField(max_length=32, primary_key=True)
    name = models.CharField(max_length=64)
    group = models.CharField(max_length=32, db_index=True)
    last_seen = models.DateTimeField()


class Tag(models.Model):
    """
    A tag read or written from the NFC page, for the list of configured
    tags. The tag itself holds its picture, app and data: this is a copy.
    """

    # As nabd sends it: "d0:02:1a:35:03:94:1d:bf"
    uid = models.CharField(max_length=64, primary_key=True)
    tech = models.CharField(max_length=16)
    name = models.CharField(max_length=64, blank=True, default="")
    picture = models.IntegerField(null=True)
    app = models.CharField(max_length=64, null=True)
    # The tag's app data as nabd sends it, UTF-8 encoded: it often holds
    # NUL characters, which PostgreSQL refuses in text.
    data = models.BinaryField(null=True)
    karotz = models.JSONField(null=True)
    written_at = models.DateTimeField(null=True)
    seen_at = models.DateTimeField(null=True)
