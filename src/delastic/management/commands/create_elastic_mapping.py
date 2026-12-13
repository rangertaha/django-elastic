"""Create the Elasticsearch mappings for the registered indexers."""

from django.core.management.base import BaseCommand, CommandError
from elasticsearch import ApiError
from elasticsearch.dsl.exceptions import IllegalOperation

from delastic.indexer import ModelIndex


class Command(BaseCommand):
    help = (
        "Create (or update) the index mapping for every registered indexer. "
        "With --delete, drop each index first so it is rebuilt from scratch."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--delete",
            action="store_true",
            help="Delete each index before creating its mapping. "
            "All documents in it are lost; run create_elastic_index after.",
        )

    def handle(self, *args, **options):
        indexers = list(ModelIndex.registry.values())
        deleted = set()
        for indexer in indexers:
            meta = indexer._meta
            if options["delete"] and (id(meta.es), meta.index) not in deleted:
                self.stdout.write(f"Deleting index: {meta.index}")
                indexer.drop()
                deleted.add((id(meta.es), meta.index))
            self.stdout.write(f"Creating mapping: {meta.index} - {indexer.__name__}")
            try:
                indexer.init()
            except (ApiError, IllegalOperation) as error:
                # Usually a field whose type changed, which Elasticsearch
                # can't update in place
                raise CommandError(
                    f"Could not update the mapping of '{meta.index}': {error}. "
                    "Rerun with --delete to rebuild the index, then run "
                    "create_elastic_index."
                ) from error
