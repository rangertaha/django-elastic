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

With multi-table inheritance (``class FeaturedArticle(Article)``), a save
of either model updates both models' indexers: the child's save writes the
parent's row, and the child inherits the parent's columns. Deleting a
child removes its document from both indexes, except with
``delete(keep_parents=True)``, which keeps the parent row and its document.

The document id is the primary key; for a composite primary key it is the
JSON list of its values (``[1, "x"]``). A ``DecimalField`` primary key with more decimal
places than the field allows (which ``full_clean()`` rejects) may be stored
rounded, and its document is then missed on delete; ``create_elastic_index``
prunes it. Overriding ``clean_id`` changes the
document id only; a model field named ``id`` is still indexed from the
model.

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
``update()`` runs Django's own ``update()`` unchanged (one statement, the
same rows and count) and reindexes the rows that match the queryset just
before or just after it, read in the same transaction on the database the
queryset uses. A row that another request inserts and that this update then
changes so it no longer matches is missed; ``create_elastic_index`` repairs
it. On a model with no indexer it is a plain ``update()``.
A reverse foreign key's ``add()`` and ``set()`` (``category.article_set.add(a)``)
update rows through the model's *base* manager, so make that an
``IndexedManager`` too::

    class Article(models.Model):
        ...
        objects = IndexedManager()

        class Meta:
            base_manager_name = "objects"

Use an unfiltered manager as the base manager (Django needs it to see every
row). The ``delastic.W001`` check warns when a model with a foreign key has
an ``IndexedManager`` default manager but a plain base manager. An ``update()`` that
changes the primary key removes the old documents and indexes the new pk
(when it's a plain value; for an expression, run ``create_elastic_index``).
An indexer that overrides ``clean_id`` can't tell the old documents' ids, so
they are left in place with a logged warning; rebuild the index
(``create_elastic_mapping --delete``, then ``create_elastic_index``) to remove
them.
Managers don't hide rows from the sync: a soft-deleted row is removed from
the index even when the base manager filters it out. ``bulk_create()`` can only reindex
rows whose primary keys come back: not with ``ignore_conflicts=True``, nor
on databases that don't return them (MySQL). It logs a warning then; run
``create_elastic_index`` to index those rows. Documents rejected by
Elasticsearch are logged to the ``delastic`` logger.

To index many instances at once, use the bulk API:

.. code-block:: python

    indexed, deleted, errors = ArticleIndex.bulk_update(
        Article.objects.iterator(), chunk_size=500
    )


Field mapping
-------------

Model fields are mapped by type; subclasses match their parent.

=====================================================  =================
Django field                                           Mapped to
=====================================================  =================
``CharField``, ``TextField`` (and URL, email, slug)    ``text``
``DateField``, ``DateTimeField``                       ``date``
``BooleanField``                                       ``boolean``
``IntegerField``, ``AutoField`` (and big, small)       ``long``
``PositiveBigIntegerField``                            ``unsigned_long``
``FloatField``                                         ``double``
``DecimalField``                                       ``double``
``UUIDField``, ``GenericIPAddressField``               ``keyword``
=====================================================  =================

Relations and other field types are skipped. Declare them on the indexer
with an ``elasticsearch.dsl`` field and a ``clean_<field>`` method.


Signals
-------

``delastic.signals`` sends:

* ``pre_index`` / ``post_index`` and ``pre_delete`` / ``post_delete`` around
  a document being written or removed: ``sender`` is the indexer class (so
  ``@receiver(post_index, sender=ArticleIndex)`` works), ``instance`` the
  model instance and ``indexer`` the indexer instance. Documents removed by
  id, whose row is already gone (pruning, a primary-key change), are
  signalled with ``instance=None``; ``indexer.doc_id`` names the document.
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
