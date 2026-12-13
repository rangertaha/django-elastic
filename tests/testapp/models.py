from django.db import models

from delastic.managers import IndexedManager


class Article(models.Model):
    """Model used to exercise the model-to-document mapping."""

    title = models.CharField(max_length=500, blank=True, null=True)
    desc = models.TextField(blank=True, null=True)
    created = models.DateTimeField(blank=True, null=True)
    url = models.URLField(max_length=500, blank=True, null=True)
    views = models.IntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        app_label = "testapp"

    def __str__(self):
        return self.title or ""


class Plain(models.Model):
    """Model with no indexer registered against it."""

    name = models.CharField(max_length=100, blank=True, null=True)

    class Meta:
        app_label = "testapp"


class ProxyArticle(Article):
    """Proxy of Article: same table, so it belongs in the same index."""

    class Meta:
        proxy = True
        app_label = "testapp"


class Note(models.Model):
    """Model whose default manager is not called ``objects``."""

    text = models.CharField(max_length=100)
    items = models.Manager()

    class Meta:
        app_label = "testapp"


class Story(models.Model):
    """Model whose manager reindexes on bulk queryset operations."""

    title = models.CharField(max_length=100)
    published = models.BooleanField(default=True)

    objects = IndexedManager()

    class Meta:
        app_label = "testapp"


class Typed(models.Model):
    """One field of each auto-mapped type, for the live-cluster tests."""

    flag = models.BooleanField(default=False)
    small = models.IntegerField(default=0)
    big = models.BigIntegerField(default=0)
    ratio = models.FloatField(default=0.0)
    price = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    day = models.DateField(null=True)
    uid = models.UUIDField(null=True)
    ip = models.GenericIPAddressField(null=True)
    email = models.EmailField(blank=True)

    class Meta:
        app_label = "testapp"


class FeaturedArticle(Article):
    """Multi-table child of Article: saving one writes an Article row."""

    badge = models.CharField(max_length=20, blank=True)

    class Meta:
        app_label = "testapp"
