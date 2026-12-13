"""Signals sent around indexing and deletion of documents."""

from django.dispatch import Signal

# Sent by an indexer instance around ``save()``/``delete()``.
# Arguments: sender (the indexer), instance (the model instance)
pre_index = Signal()
post_index = Signal()

pre_delete = Signal()
post_delete = Signal()

# Sent by an indexer class around ``init()`` and ``drop()``.
# Arguments: sender (the indexer class), mapping (init) or index (drop)
mapping_pre_index = Signal()
mapping_post_index = Signal()

mapping_pre_delete = Signal()
mapping_post_delete = Signal()
