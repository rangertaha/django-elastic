"""Django system checks for the indexer configuration."""

from typing import Any

from django.core import checks

from .indexer import ModelIndex


@checks.register()
def check_shared_indexes(app_configs=None, **kwargs):
    """Two models in one index would overwrite each other's documents,
    since documents are keyed by primary key."""
    errors = []
    seen: dict[tuple[int, str], Any] = {}
    for indexer in ModelIndex.registry.values():
        try:
            client = indexer._meta.es
        except Exception as error:
            # Bad DJANGO_ELASTIC hosts/options: report them, don't crash
            # every command that runs checks
            return [
                checks.Error(
                    f"Could not build the Elasticsearch client: {error}",
                    hint="Check the 'hosts' and 'options' in DJANGO_ELASTIC.",
                    obj=indexer,
                    id="delastic.E002",
                )
            ]
        key = (id(client), indexer._meta.index)
        other = seen.setdefault(key, indexer)
        # Even a proxy and its concrete model conflict: both indexers update
        # on every save, and one may delete what the other indexed
        if other is not indexer:
            errors.append(
                checks.Error(
                    f"{indexer.__name__} and {other.__name__} both write to "
                    f"the index '{indexer._meta.index}'.",
                    hint="Give each indexer its own Meta.index, or leave "
                    "Meta.index unset to get one index per model.",
                    obj=indexer,
                    id="delastic.E001",
                )
            )
    return errors
