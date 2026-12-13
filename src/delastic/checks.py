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


@checks.register()
def check_base_managers(app_configs=None, **kwargs):
    """A reverse foreign key's ``add()`` and ``set()`` update rows through
    the model's base manager, so an ``IndexedManager`` default manager alone
    doesn't see them."""
    from .managers import IndexedQuerySet

    warnings = []
    for model in {m._meta.concrete_model for m in ModelIndex.registry}:
        has_foreign_key = any(
            field.many_to_one
            and field.concrete
            # related_name="+": no reverse manager, so no add()/set()
            and not (field.remote_field.related_name or "").endswith("+")
            for field in model._meta.fields
        )
        if not has_foreign_key:
            continue
        default = model._default_manager.get_queryset()
        base = model._base_manager.get_queryset()
        if isinstance(default, IndexedQuerySet) and not isinstance(
            base, IndexedQuerySet
        ):
            warnings.append(
                checks.Warning(
                    f"{model._meta.label} uses IndexedManager, but its base "
                    "manager doesn't: rows changed through a reverse foreign "
                    "key's add() or set() won't be reindexed.",
                    hint=(
                        "Add an unfiltered IndexedManager and name it in "
                        "Meta.base_manager_name."
                    ),
                    obj=model,
                    id="delastic.W001",
                )
            )
    return warnings
