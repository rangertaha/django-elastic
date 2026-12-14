"""Django application configuration for django-elastic."""

from django.apps import AppConfig
from django.utils.module_loading import autodiscover_modules


class ElasticConfig(AppConfig):
    name = "delastic"
    verbose_name = "Elasticsearch"

    def ready(self):
        from . import tasks  # noqa: F401

        autodiscover_modules("indexer", "indexers")
