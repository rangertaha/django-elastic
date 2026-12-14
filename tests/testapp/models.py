from django.db import models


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


class Typed(models.Model):
    """Model with one field of each type the indexer maps."""

    name = models.CharField(max_length=100, blank=True, default="")
    slug = models.SlugField(blank=True, default="")
    count = models.IntegerField(default=0)
    small = models.PositiveSmallIntegerField(default=0)
    big = models.BigIntegerField(default=0)
    ratio = models.FloatField(default=0)
    price = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    flag = models.BooleanField(default=False)
    day = models.DateField(null=True, blank=True)
    stamp = models.DateTimeField(null=True, blank=True)
    skipped = models.TextField(blank=True, default="")
    article = models.ForeignKey(Article, null=True, on_delete=models.SET_NULL)

    items = models.Manager()

    class Meta:
        app_label = "testapp"
