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

from django.db import models, router, transaction

from .indexer import ModelIndex
from .tasks import logger, run_logged

# pk__in lists are split so they stay under database parameter limits
REINDEX_BATCH = 500


class IndexedQuerySet(models.QuerySet):
    def update(self, **kwargs):
        """``QuerySet.update()``, then reindex the rows it changed.

        The update itself is Django's, unchanged: one statement, same rows,
        same count. To know which rows to reindex, the matching pks are read
        just before and just after it, in the same transaction on the write
        database; rows matching at either moment are reindexed (reindexing
        an unchanged row is harmless).
        """
        if not ModelIndex.indexers_for_model(self.model):
            return super().update(**kwargs)
        # The checks QuerySet.update() makes, before reading anything
        self._not_support_combined_queries("update")
        if self.query.is_sliced:
            raise TypeError("Cannot update a query once a slice has been taken.")
        db = self._db or router.db_for_write(self.model, **self._hints)
        # The pk's columns (several for a composite pk) that kwargs set
        pk_fields = self.model._meta.pk_fields
        new_parts = {
            i: kwargs[name]
            for i, field in enumerate(pk_fields)
            for name in (field.name, field.attname)
            if name in kwargs
        }
        for i, value in new_parts.items():
            if isinstance(value, models.Model):
                new_parts[i] = value.pk  # update(owner=user) on a OneToOne pk
        queryset = self.using(db)
        with transaction.atomic(using=db, savepoint=False):
            pks = queryset._read_pks()
            rows = models.QuerySet.update(queryset, **kwargs)
            # Rows that match only now, e.g. inserted by another request
            # before the update ran
            after = queryset._read_pks()
        # As QuerySet.update(): the cached rows are out of date
        self._result_cache = None
        if not new_parts:
            self._reindex(list(dict.fromkeys([*pks, *after])), db)
            return rows
        # The rows now live under new pks: drop the old documents and index
        # the new pks, when they are plain values
        if any(hasattr(v, "resolve_expression") for v in new_parts.values()):
            logger.warning(
                "update() set the primary key of %s rows to an expression; "
                "run create_elastic_index to index the changed rows.",
                self.model._meta.label,
            )
            changed = []
        elif len(pk_fields) == 1:
            changed = [new_parts[0]]
        else:
            changed = [
                tuple(new_parts.get(i, part) for i, part in enumerate(pk)) for pk in pks
            ]
        self._reindex(pks, db, delete_missing=True)
        self._reindex(list(dict.fromkeys([*changed, *after])), db)
        return rows

    update.alters_data = True  # type: ignore[attr-defined]

    def _read_pks(self):
        # A filter across a to-many relation repeats pks
        return list(dict.fromkeys(self.values_list("pk", flat=True)))

    # bulk_update() needs no override: Django runs it as update() calls on
    # this queryset, which reindex the rows

    def bulk_create(self, objs, *args, **kwargs):
        objs = super().bulk_create(objs, *args, **kwargs)
        missing = sum(obj.pk is None for obj in objs)
        if missing and ModelIndex.indexers_for_model(self.model):
            # ignore_conflicts=True, or a database that doesn't return pks
            logger.warning(
                "bulk_create() returned no pk for %d %s row(s), so they "
                "weren't indexed; run create_elastic_index to index them.",
                missing,
                self.model._meta.label,
            )
        db = self._db or router.db_for_write(self.model, **self._hints)
        self._reindex([obj.pk for obj in objs if obj.pk is not None], db)
        return objs

    def _reindex(self, pks, db, delete_missing=False):
        indexers = ModelIndex.indexers_for_model(self.model)
        if not pks or not indexers:
            return

        description = f"{len(pks)} {self.model._meta.label} row(s)"

        def reindex():
            for indexer in indexers:
                _, _, errors = indexer.sync_rows(
                    indexer.pks_from(self.model, pks, db),
                    using=db,
                    batch_size=REINDEX_BATCH,
                    delete_missing=delete_missing,
                )
                if errors:
                    logger.error(
                        "Elasticsearch rejected %d document(s) for %s: %s",
                        len(errors),
                        description,
                        errors[:5],
                    )

        transaction.on_commit(partial(run_logged, reindex, description), using=db)


IndexedManager = models.Manager.from_queryset(IndexedQuerySet)
