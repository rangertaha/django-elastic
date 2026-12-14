"""Create or update the Elasticsearch mapping of each registered indexer."""

from django.core.management.base import BaseCommand

from delastic.indexer import ModelIndex


class Command(BaseCommand):
    help = "Creates the index and mapping in Elasticsearch for every indexer."

    def handle(self, *args, **options):
        for model, indexer in list(ModelIndex.registry.items()):
            if isinstance(model, str):
                continue
            self.stdout.write(
                f"Mapping: {indexer.__name__} -> index {indexer._meta.index}"
            )
            indexer.init()
