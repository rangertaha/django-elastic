"""Signals sent around indexing and deletion of documents."""

from django.dispatch import Signal

# Sent with sender=<indexer instance> and instance=<model instance>.
pre_index = Signal()
post_index = Signal()

pre_delete = Signal()
post_delete = Signal()

mapping_pre_index = Signal()
mapping_post_index = Signal()

mapping_pre_delete = Signal()
mapping_post_delete = Signal()
