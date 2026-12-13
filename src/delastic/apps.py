"""Django application configuration for django-elastic."""

from django.apps import AppConfig
from django.utils.module_loading import autodiscover_modules


class ElasticConfig(AppConfig):
    name = "delastic"
    verbose_name = "Elasticsearch"

    def ready(self):
        # Connect the post_save/post_delete receivers and register the
        # system checks
        from . import checks, tasks  # noqa: F401

        # Register every app's indexers (``<app>/indexers.py``) up front, so
        # saves from a shell, a worker or a command are indexed too
        autodiscover_modules("indexers")
