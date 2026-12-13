"""Index the registered Django models in Elasticsearch."""

from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError

from delastic.indexer import ModelIndex


class Command(BaseCommand):
    help = "Index every instance of the models that have an indexer."

    def add_arguments(self, parser):
        parser.add_argument(
            "models",
            nargs="*",
            metavar="app_label.Model",
            help="Only index these models (default: all registered models).",
        )
        parser.add_argument(
            "--no-prune",
            action="store_true",
            help="Keep documents whose row no longer exists (by default they "
            "are removed).",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=500,
            help="Rows read and documents sent per bulk request (default: 500).",
        )

    def handle(self, *args, **options):
        models = list(ModelIndex.registry)
        if options["models"]:
            wanted = {m.lower() for m in options["models"]}
            models = [m for m in models if m._meta.label_lower in wanted]
            unknown = wanted - {m._meta.label_lower for m in models}
            if unknown:
                self.stderr.write(
                    f"No indexer registered for: {', '.join(sorted(unknown))}"
                )
        failed = 0
        for model in models:
            failed += self.index_model(
                model, options["batch_size"], prune=not options["no_prune"]
            )
        if failed:
            raise CommandError(f"{failed} document(s) failed to index.")

    def index_model(self, model, batch_size=500, prune=True):
        manager = model._default_manager
        self.stdout.write(f"Indexing: {manager.count()} - {model.__name__}...")
        indexer_cls = ModelIndex.indexer_for_model(model)
        indexed, deleted, errors = indexer_cls.bulk_update(
            manager.iterator(chunk_size=batch_size), chunk_size=batch_size
        )
        self.stdout.write(f"  {indexed} indexed, {deleted} removed")
        if prune:
            try:
                orphans, prune_errors = indexer_cls.prune(batch_size=batch_size)
            except ImproperlyConfigured as reason:
                self.stderr.write(f"  Not pruning: {reason}")
            else:
                errors += prune_errors
                self.stdout.write(f"  {orphans} orphaned document(s) removed")
        for item in errors[:10]:
            self.stderr.write(f"  {item}")
        if len(errors) > 10:
            self.stderr.write(f"  ... and {len(errors) - 10} more")
        return len(errors)
