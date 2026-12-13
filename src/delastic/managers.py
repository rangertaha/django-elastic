"""A queryset and manager that keep the index in sync on bulk operations.

``QuerySet.update()``, ``bulk_create()`` and ``bulk_update()`` don't send
model signals, so the signal receivers never see those rows. Use
``IndexedManager`` (or ``IndexedQuerySet.as_manager()``) on a model to have
them reindexed after the transaction commits::

    class Article(models.Model):
        ...
        objects = IndexedManager()
"""

from functools import partial

from django.db import models, transaction

from .indexer import ModelIndex
from .tasks import run_logged

# pk__in lists are split so they stay under database parameter limits
REINDEX_BATCH = 500


class IndexedQuerySet(models.QuerySet):
    def update(self, **kwargs):
        # Read the pks first: the update may move rows out of the filter
        pks = list(self.values_list("pk", flat=True))
        rows = super().update(**kwargs)
        self._reindex(pks)
        return rows

    # bulk_update() needs no override: Django runs it as update() calls on
    # this queryset, which reindex the rows

    def bulk_create(self, objs, *args, **kwargs):
        objs = super().bulk_create(objs, *args, **kwargs)
        # Databases that can't return new pks (e.g. MySQL) leave them unset;
        # those rows need create_elastic_index
        self._reindex([obj.pk for obj in objs if obj.pk is not None])
        return objs

    def _reindex(self, pks):
        indexers = ModelIndex.indexers_for_model(self.model)
        if not pks or not indexers:
            return

        def reindex():
            for indexer in indexers:
                indexer.sync_rows(pks, using=self.db, batch_size=REINDEX_BATCH)

        description = f"{len(pks)} {self.model._meta.label} row(s)"
        transaction.on_commit(partial(run_logged, reindex, description), using=self.db)


IndexedManager = models.Manager.from_queryset(IndexedQuerySet)
