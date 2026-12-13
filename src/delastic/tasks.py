"""Signal receivers that keep Elasticsearch in sync with model saves.

Connected by :meth:`delastic.apps.ElasticConfig.ready`. Elasticsearch is
updated once the database transaction commits, so a rolled-back save or
delete never reaches the index.
"""

import logging
from functools import partial

from django.db import transaction
from django.db.models.signals import post_delete, post_save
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


def _sync(indexer, using):
    """Index the row as committed, not the in-memory instance: it may hold
    unsaved edits (``save(update_fields=...)``), later changes in the same
    transaction, or unresolved ``F()`` expressions."""
    if indexer.doc_id is not None:
        type(indexer).sync_row(indexer.instance.pk, using=using)


@receiver(post_save, dispatch_uid="delastic.es_index_instance")
def es_index_instance(sender, instance, using=None, **kwargs):
    """Index a saved instance, or drop it from the index if it is no
    longer indexable. Indexers of proxies and multi-table parents count:
    the row is one of theirs too."""
    for indexer in ModelIndex.indexers_for_instance(instance):
        transaction.on_commit(
            partial(run_logged, partial(_sync, indexer, using), _describe(instance)),
            using=using,
        )


@receiver(post_delete, dispatch_uid="delastic.es_delete_instance")
def es_delete_instance(sender, instance, using=None, **kwargs):
    """Remove a deleted instance from the index."""
    for indexer in ModelIndex.indexers_for_instance(instance):
        transaction.on_commit(
            partial(run_logged, indexer.delete, _describe(instance)), using=using
        )
