Indexers
========

An indexer maps one Django model to one Elasticsearch index. Subclass
:class:`~delastic.indexer.ModelIndex` and point ``Meta.model`` at the model;
defining the class registers it. Put indexers in each app's ``indexers.py``:
django-elastic imports those modules at startup, so saves from a shell, a
task worker or a management command are indexed too.

.. code-block:: python

    from elasticsearch.dsl import Keyword, Text

    from delastic.indexer import ModelIndex

    class ArticleIndex(ModelIndex):
        title = Text(analyzer="english")
        category = Keyword()

        class Meta:
            model = Article
            fields = ["title", "desc", "created"]

        def clean_category(self):
            return self.instance.category.slug

        def indexable(self):
            return self.instance.active


Meta options
------------

``model``
    The Django model to index.

``index``
    Index name. Defaults to ``<DJANGO_ELASTIC["index"]>-<app_label>-<model_name>``,
    one index per model. Two models in one index would overwrite each
    other's documents, so ``manage.py check`` reports it as ``delastic.E001``.

``client``
    An ``elasticsearch.Elasticsearch`` instance. Defaults to one client shared
    by all indexers, built from the ``DJANGO_ELASTIC`` setting.

``fields`` / ``exclude``
    Limit the model fields that are mapped and indexed.

``doc_type``
    Kept for older code; Elasticsearch no longer has mapping types.

A model has one indexer; defining a second raises ``ImproperlyConfigured``.
Subclass the first to change it, which replaces it.

A subclass without its own ``Meta`` inherits its parent's. To change one
option, subclass it: ``class Meta(ArticleIndex.Meta): index = "news"``.

A proxy model can have its own indexer, in its own index. Since a proxy
shares its concrete model's table, saving or deleting a row through either
model updates both indexers. A proxy without an indexer of its own is
indexed by its concrete model's.

Fields an instance was loaded without (``.only()``, ``.defer()``) are
fetched in one query when the document is built. Deletes don't build the
document, so ``clean_<field>`` methods never run for a deleted row.


When documents are written
--------------------------

Saves and deletes reach Elasticsearch once the database transaction
commits (``transaction.on_commit``), so a rolled-back change never touches
the index. Outside a transaction that is immediately. The row is read back
from the database at that point, so the document holds what was committed,
not unsaved edits on the instance (``save(update_fields=...)``) or
unresolved ``F()`` expressions. Rows the model's default manager hides,
such as soft-deleted ones, are removed from the index.

A save of a multi-table child (``class FeaturedArticle(Article)``) also
updates the parent's indexer, since it writes the parent's row too.

If Elasticsearch is unreachable, the error is logged to the ``delastic``
logger rather than raised, since the database change has already
committed. ``create_elastic_index`` brings the index back in line: it
reindexes every row and removes documents whose row is gone
(``--no-prune`` keeps them).

Two limits to know about:

* Concurrent writes to one row are indexed in the order their updates
  reach Elasticsearch, which can differ from the commit order. Each update
  rereads the row, so this only happens when two commits land within
  moments of each other. ``create_elastic_index`` repairs it.
* A document only changes when its own row is saved. If ``clean_<field>``
  reads a related object, such as ``self.instance.category.slug``, renaming
  the category doesn't reindex its articles; nor do the ``SET_NULL`` /
  ``SET_DEFAULT`` updates Django makes when a related row is deleted.
  Reindex the dependents yourself:

  .. code-block:: python

      @receiver(post_save, sender=Category)
      def reindex_articles(sender, instance, **kwargs):
          pks = list(instance.article_set.values_list("pk", flat=True))
          transaction.on_commit(lambda: ArticleIndex.sync_rows(pks))

``QuerySet.update()``, ``bulk_create()`` and ``bulk_update()`` don't send
model signals. Give the model an ``IndexedManager`` and those rows are
reindexed after commit too:

.. code-block:: python

    from delastic.managers import IndexedManager

    class Article(models.Model):
        ...
        objects = IndexedManager()

For a custom queryset, subclass ``delastic.managers.IndexedQuerySet``.
``bulk_create()`` can only reindex rows whose primary keys the database
returns (PostgreSQL, SQLite, MariaDB 10.5+); run ``create_elastic_index``
for the rest.

To index many instances at once, use the bulk API:

.. code-block:: python

    indexed, deleted, errors = ArticleIndex.bulk_update(
        Article.objects.iterator(), chunk_size=500
    )


Field mapping
-------------

Model fields are mapped by type; subclasses match their parent.

=====================================================  ===========
Django field                                           Mapped to
=====================================================  ===========
``CharField``, ``TextField`` (and URL, email, slug)    ``text``
``DateField``, ``DateTimeField``                       ``date``
``BooleanField``                                       ``boolean``
``IntegerField``, ``AutoField``                        ``integer``
``BigIntegerField``, ``BigAutoField``                  ``long``
``FloatField``                                         ``float``
``DecimalField``                                       ``double``
``UUIDField``, ``GenericIPAddressField``               ``keyword``
=====================================================  ===========

Relations and other field types are skipped. Declare them on the indexer
with an ``elasticsearch.dsl`` field and a ``clean_<field>`` method.


Signals
-------

``delastic.signals`` sends:

* ``pre_index`` / ``post_index`` and ``pre_delete`` / ``post_delete`` around
  a document being written or removed (``sender`` is the indexer,
  ``instance`` the model instance).
* ``mapping_pre_index`` / ``mapping_post_index`` around
  :meth:`~delastic.indexer.IndexMeta.init` (with ``mapping``), and
  ``mapping_pre_delete`` / ``mapping_post_delete`` around
  :meth:`~delastic.indexer.IndexMeta.drop` (with ``index``).


API
---

.. autoclass:: delastic.indexer.ModelIndex
   :members: save, delete, update, indexable, search

.. autoclass:: delastic.indexer.IndexMeta
   :members: init, drop, bulk_update, sync_rows, sync_row, prune, indexer_for_model, indexers_for_model

.. autofunction:: delastic.indexer.default_index
