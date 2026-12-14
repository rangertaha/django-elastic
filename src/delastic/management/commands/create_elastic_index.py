"""Index the registered Django models in Elasticsearch."""

from django.core.management.base import BaseCommand

from delastic.indexer import ModelIndex
from delastic.tasks import update_index


class Command(BaseCommand):
    help = "Indexes every instance of the models that have an indexer."

    def index_model(self, model):
        manager = model._default_manager
        self.stdout.write(f"Indexing: {manager.count()} - {model.__name__}...")
        for instance in manager.iterator():
            indexer = ModelIndex.indexer_for_instance(instance)
            if indexer is not None:
                update_index(indexer)

    def handle(self, **options):
        for model in list(ModelIndex.registry):
            if not isinstance(model, str):
                self.index_model(model)
