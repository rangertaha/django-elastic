"""Signal receivers that keep Elasticsearch in sync with model saves.

Connected by :meth:`delastic.apps.ElasticConfig.ready`. Elasticsearch is
updated once the database transaction commits, so a rolled-back save or
delete never reaches the index.
"""

import logging
from functools import partial

from django.apps import apps
from django.core.exceptions import AppRegistryNotReady
from django.db import transaction
from django.db.models.signals import class_prepared, post_delete, post_save
from django.dispatch import receiver

from .indexer import ModelIndex

logger = logging.getLogger("delastic")


def run_logged(action, description):
    """Run an index update after commit. A failure is logged, not raised:
    the database change has already committed, and raising would skip the
    project's other on-commit callbacks. ``create_elastic_index`` repairs
    any document left stale."""
    try:
        action()
    except Exception:
        logger.exception("Elasticsearch update failed for %s", description)


def _describe(instance):
    return f"{instance._meta.label} {instance.pk}"


def _sync(indexer_cls, model, pk, using):
    """Index the row as committed, not the in-memory instance: it may hold
    unsaved edits (``save(update_fields=...)``), later changes in the same
    transaction, or unresolved ``F()`` expressions."""
    # A multi-table parent's or child's row may have another pk
    for row_pk in indexer_cls.pks_from(model, [pk], using):
        indexer_cls.sync_row(row_pk, using=using)


@receiver(post_save, dispatch_uid="delastic.es_index_instance")
def es_index_instance(sender, instance, using=None, **kwargs):
    """Index a saved instance, or drop it from the index if it is no
    longer indexable. Indexers of proxies and multi-table parents count:
    the row is one of theirs too."""
    # The pk is read now: the same object may be saved again as a new row
    # (``obj.pk = None; obj.save()``) before the transaction commits
    for indexer_cls in ModelIndex.indexers_for_model(type(instance)):
        transaction.on_commit(
            partial(
                run_logged,
                partial(_sync, indexer_cls, type(instance), instance.pk, using),
                _describe(instance),
            ),
            using=using,
        )


def es_delete_instance(sender, instance, using=None, **kwargs):
    """Remove a deleted instance from the index."""
    for indexer_cls in ModelIndex.indexers_for_delete(type(instance)):
        try:
            # Builds the document id now, while the instance still has its pk
            indexer = indexer_cls(instance)
        except Exception:
            # A failing clean_id must not roll back the user's delete, nor
            # keep the other indexers from deleting their documents
            logger.exception(
                "Could not prepare the %s delete for %s",
                indexer_cls.__name__,
                _describe(instance),
            )
            continue
        transaction.on_commit(
            partial(run_logged, indexer.delete, _describe(instance)), using=using
        )


# The delete receiver is connected per indexed model rather than for every
# model: any post_delete receiver for a model turns off Django's fast
# (single-query) deletes for it.


def _connect_delete(model):
    post_delete.connect(
        es_delete_instance,
        sender=model,
        dispatch_uid=f"delastic.es_delete_instance.{model._meta.label}",
    )


def connect_deletes(model):
    """Remove documents when rows of ``model``'s table are deleted, through
    the concrete model or any of its proxies. Called when an indexer is
    registered."""
    concrete = model._meta.concrete_model
    _connect_delete(model)
    _connect_delete(concrete)
    try:
        models = apps.get_models()
    except AppRegistryNotReady:
        return  # proxies defined later are caught by class_prepared
    for other in models:
        if other._meta.concrete_model is concrete:
            _connect_delete(other)


@receiver(class_prepared, dispatch_uid="delastic.connect_new_proxy")
def _connect_new_proxy(sender, **kwargs):
    if ModelIndex.indexers_for_delete(sender):
        _connect_delete(sender)
