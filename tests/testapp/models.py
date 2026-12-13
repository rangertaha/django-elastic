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


class Measured(models.Model):
    """Numeric and date fields for SearchView filter tests."""

    ratio = models.FloatField(default=0.0)
    day = models.DateField(null=True)

    class Meta:
        app_label = "testapp"


class Coded(models.Model):
    """Natural CharField primary key."""

    code = models.CharField(max_length=20, primary_key=True)
    name = models.CharField(max_length=50, blank=True)

    objects = IndexedManager()

    class Meta:
        app_label = "testapp"


class LiveManager(IndexedManager):
    def get_queryset(self):
        return super().get_queryset().filter(deleted=False)


class SoftDeleted(models.Model):
    """Soft-delete model whose *base* manager filters too."""

    title = models.CharField(max_length=50)
    deleted = models.BooleanField(default=False)

    objects = LiveManager()
    all_objects = IndexedManager()

    class Meta:
        app_label = "testapp"
        base_manager_name = "objects"


class Stamped(models.Model):
    """A non-date field named timestamp."""

    timestamp = models.BigIntegerField(null=True)

    class Meta:
        app_label = "testapp"


class Pair(models.Model):
    """Composite primary key (Django 5.2+)."""

    pk = models.CompositePrimaryKey("a", "b")
    a = models.IntegerField()
    b = models.CharField(max_length=10)
    name = models.CharField(max_length=20, blank=True)

    objects = IndexedManager()

    class Meta:
        app_label = "testapp"


class Priced(models.Model):
    """Decimal primary key."""

    code = models.DecimalField(max_digits=6, decimal_places=2, primary_key=True)
    name = models.CharField(max_length=20, blank=True)

    objects = IndexedManager()

    class Meta:
        app_label = "testapp"


class Profile(models.Model):
    """One-to-one primary key."""

    owner = models.OneToOneField(Plain, on_delete=models.CASCADE, primary_key=True)
    bio = models.CharField(max_length=20, blank=True)

    objects = IndexedManager()

    class Meta:
        app_label = "testapp"


class Shelf(models.Model):
    name = models.CharField(max_length=20, blank=True)

    class Meta:
        app_label = "testapp"


class Book(models.Model):
    """Foreign key, with IndexedManager as the base manager too."""

    shelf = models.ForeignKey(Shelf, null=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=20, blank=True)

    objects = IndexedManager()

    class Meta:
        app_label = "testapp"
        base_manager_name = "objects"


class Leaflet(models.Model):
    """Foreign key, IndexedManager default manager, plain base manager."""

    shelf = models.ForeignKey(Shelf, null=True, on_delete=models.SET_NULL)

    objects = IndexedManager()

    class Meta:
        app_label = "testapp"


class Token(models.Model):
    """UUID primary key."""

    key = models.UUIDField(primary_key=True)

    class Meta:
        app_label = "testapp"


class Event(models.Model):
    """DateTimeField primary key."""

    at = models.DateTimeField(primary_key=True)
    name = models.CharField(max_length=20, blank=True)

    objects = IndexedManager()

    class Meta:
        app_label = "testapp"


class Part(models.Model):
    """Several per Story, for filters across a to-many relation."""

    story = models.ForeignKey(Story, on_delete=models.CASCADE)

    class Meta:
        app_label = "testapp"


class Left(models.Model):
    left_id = models.AutoField(primary_key=True)
    x = models.CharField(max_length=20, blank=True)

    class Meta:
        app_label = "testapp"


class Right(models.Model):
    right_id = models.AutoField(primary_key=True)
    y = models.CharField(max_length=20, blank=True)

    class Meta:
        app_label = "testapp"


class Both(Left, Right):
    """Multi-table inheritance from two parents: pks differ per table."""

    class Meta:
        app_label = "testapp"
