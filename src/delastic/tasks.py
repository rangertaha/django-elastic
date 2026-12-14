"""Signal receivers that keep Elasticsearch in sync with model saves."""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .indexer import ModelIndex


def update_index(indexer):
    """Index the instance, or remove it if ``indexable()`` returns False."""
    indexable = getattr(indexer, "indexable", None)
    if callable(indexable) and not indexable():
        indexer.delete()
    else:
        indexer.save()


@receiver(post_save)
def es_index_instance(sender, instance, created, **kwargs):
    """Index a model instance when it is saved."""
    indexer = ModelIndex.indexer_for_instance(instance)
    if indexer is not None:
        update_index(indexer)


@receiver(post_delete)
def es_delete_instance(sender, instance, **kwargs):
    """Remove a model instance from the index when it is deleted."""
    indexer = ModelIndex.indexer_for_instance(instance)
    if indexer is not None:
        indexer.delete()
