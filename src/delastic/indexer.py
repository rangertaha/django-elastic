"""Map Django models to Elasticsearch documents and index them."""

import re
from collections import deque
from datetime import UTC, datetime
from functools import cache, cached_property
from itertools import batched, chain
from typing import Any, ClassVar

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.signals import setting_changed
from django.db import models
from django.dispatch import receiver
from elasticsearch import Elasticsearch, NotFoundError
from elasticsearch.dsl import (
    Boolean,
    Date,
    Double,
    Field,
    Float,
    Integer,
    Keyword,
    Long,
    Mapping,
    Search,
    Text,
)
from elasticsearch.helpers import scan, streaming_bulk

from .settings import elastic_hosts, get_settings
from .signals import (
    mapping_post_delete,
    mapping_post_index,
    mapping_pre_delete,
    mapping_pre_index,
    post_delete,
    post_index,
    pre_delete,
    pre_index,
)


@cache
def default_client():
    """The Elasticsearch client shared by every indexer that doesn't set
    ``Meta.client``, built from the project settings on first use."""
    return Elasticsearch(hosts=elastic_hosts(), **get_settings()["options"])


@receiver(setting_changed)
def _reset_default_client(setting, **kwargs):
    if setting == "DJANGO_ELASTIC":
        default_client.cache_clear()


def default_index(model=None):
    """Default index name: ``<index>-<app_label>-<model_name>`` for a model,
    or the bare ``<index>`` setting without one.

    One index per model, so primary keys of different models can't
    overwrite each other's documents.
    """
    prefix = get_settings()["index"]
    if model is None:
        return prefix.lower()
    return f"{prefix}-{model._meta.app_label}-{model._meta.model_name}".lower()


# Django field class -> Elasticsearch DSL field class. Matched with
# ``isinstance`` in order, so subclasses (URLField, EmailField, SlugField,
# BigAutoField, ...) are covered and the more specific entries come first.
DJANGO_TO_DSL_FIELDS: list[tuple[type[models.Field], type[Field]]] = [
    (models.BooleanField, Boolean),
    (models.BigIntegerField, Long),
    (models.BigAutoField, Long),
    (models.PositiveBigIntegerField, Long),
    (models.IntegerField, Integer),
    (models.AutoField, Integer),
    (models.SmallAutoField, Integer),
    (models.FloatField, Float),
    (models.DecimalField, Double),
    (models.DateField, Date),
    (models.UUIDField, Keyword),
    (models.GenericIPAddressField, Keyword),
    (models.CharField, Text),
    (models.TextField, Text),
]


class IndexMeta(type):
    # Attributes the metaclass attaches to every indexer class it creates.
    # ``registry`` maps each model to its indexer class; ``mapping`` is the
    # class's own Elasticsearch mapping.
    registry: dict[Any, Any]
    _meta: "IndexOptions"
    mapping: Mapping
    fields: dict[str, Any]
    clean_id: Any

    def __new__(cls, name, bases, attrs):
        attrs["_meta"] = IndexOptions(name, bases, attrs)
        return super().__new__(cls, name, bases, attrs)

    def __init__(cls, name, bases, dct):
        if not hasattr(cls, "registry"):
            cls.registry = {}
        else:
            if cls._meta.model:
                cls._register(cls._meta.model)

            cls.mapping = Mapping()
            # Build the mapping from the django model, then let fields
            # declared on the indexer override (or add to) it
            if cls._meta.model:
                cls._update_mapping_from_model(cls._meta.model)
            cls._update_mapping_from_indexer()

            cls.fields = cls.mapping.to_dict().get("properties", {})

        super().__init__(name, bases, dct)

    def _register(cls, model):
        current = cls.registry.get(model)
        if current is not None and not (
            # A subclass overriding its parent's indexer
            issubclass(cls, current)
            # The same class again, e.g. its module was imported twice
            or (current.__module__, current.__qualname__)
            == (cls.__module__, cls.__qualname__)
        ):
            raise ImproperlyConfigured(
                f"{model._meta.label} already has an indexer, "
                f"{current.__module__}.{current.__qualname__}. A model can only "
                "have one; subclass it to change it."
            )
        cls.registry[model] = cls

    def _wanted(cls, name):
        """Whether a field passes the ``Meta.fields``/``Meta.exclude`` filter."""
        if cls._meta.fields and name not in cls._meta.fields:
            return False
        return name not in cls._meta.exclude

    def _update_mapping_from_model(cls, model):
        for field in model._meta.get_fields():
            name, value = cls._translate_field(field)
            if name and value and cls._wanted(name):
                cls.mapping.field(name, value())

    def _update_mapping_from_indexer(cls):
        for name in dir(cls):
            value = getattr(cls, name, None)
            if isinstance(value, Field) and name not in cls._meta.exclude:
                cls.mapping.field(name, value)

    def _translate_field(cls, field):
        # Reverse relations and many-to-many fields have no single value to
        # index; foreign keys are left to the indexer to declare.
        if not getattr(field, "concrete", False) or field.is_relation:
            return None, None
        for django_cls, dsl_cls in DJANGO_TO_DSL_FIELDS:
            if isinstance(field, django_cls):
                return field.name, dsl_cls
        return None, None

    def indexer_for_instance(cls, instance):
        """An indexer for the instance, or None if its model has none.

        A proxy model without its own indexer uses its concrete model's,
        since they share a table and so a primary key space.
        """
        model = type(instance)
        indexer = cls.registry.get(model) or cls.registry.get(
            model._meta.concrete_model
        )
        if indexer is not None:
            return indexer(instance)
        return None

    def indexer_for_model(cls, model):
        return cls.registry.get(model, None)

    def indexers_for_model(cls, model):
        """Every indexer whose rows a save of ``model`` writes: the concrete
        model's and its proxies', plus those of multi-table parents, whose
        row is saved along with the child's."""
        tables = {model._meta.concrete_model, *model._meta.get_parent_list()}
        return [
            indexer
            for registered, indexer in cls.registry.items()
            if registered._meta.concrete_model in tables
        ]

    def indexers_for_instance(cls, instance):
        return [indexer(instance) for indexer in cls.indexers_for_model(type(instance))]

    def init(cls):
        """Create the index, or update its mapping if it already exists."""
        mapping_pre_index.send(sender=cls, mapping=cls.mapping)
        cls.mapping.save(cls._meta.index, using=cls._meta.es)
        mapping_post_index.send(sender=cls, mapping=cls.mapping)

    def sync_row(cls, pk, using=None):
        """One row's :meth:`sync_rows`, with single requests instead of the
        bulk API."""
        model = cls._meta.model
        row = model._default_manager.using(using).filter(pk=pk).first()
        if row is not None:
            cls(row).update()
            return
        hidden = model._base_manager.using(using).filter(pk=pk).first()
        if hidden is not None:
            cls(hidden).delete()

    def sync_rows(cls, pks, using=None, batch_size=500):
        """Bring the documents for ``pks`` in line with the database.

        Rows are read fresh, through the model's default manager: those it
        returns are indexed (or removed if not indexable), and rows it hides,
        e.g. soft-deleted ones, are removed. Pks with no row at all are left
        alone; their delete signal removes them.
        """
        model = cls._meta.model
        indexed = deleted = 0
        errors: list[Any] = []
        for batch in batched(pks, batch_size):
            rows = list(model._default_manager.using(using).filter(pk__in=batch))
            found = {row.pk for row in rows}
            hidden = list(
                model._base_manager.using(using).filter(
                    pk__in=[pk for pk in batch if pk not in found]
                )
            )
            i, d, e = cls.bulk_update(rows, chunk_size=batch_size, remove=hidden)
            indexed, deleted, errors = indexed + i, deleted + d, errors + e
        return indexed, deleted, errors

    def prune(cls, using=None, batch_size=500):
        """Remove documents whose row is gone from the default manager, e.g.
        because Elasticsearch was down when it was deleted. Returns
        ``(removed, errors)``.

        Needs document ids to be primary keys, the default ``clean_id``.
        """
        if cls.clean_id is not BaseModelIndex.clean_id:
            raise ImproperlyConfigured(
                f"{cls.__name__} overrides clean_id, so its documents can't be "
                "matched to rows; rebuild the index instead."
            )
        model = cls._meta.model
        pk_field = model._meta.pk
        try:
            # Make recent writes visible to the scan
            cls._meta.es.indices.refresh(index=cls._meta.index)
            hits = scan(
                cls._meta.es,
                index=cls._meta.index,
                query={"query": {"match_all": {}}},
                _source=False,
            )
            orphans = []
            for page in batched((hit["_id"] for hit in hits), batch_size):
                pks = {}
                for doc_id in page:
                    try:
                        pks[pk_field.to_python(doc_id)] = doc_id
                    except ValidationError:
                        orphans.append(doc_id)
                existing = set(
                    model._default_manager.using(using)
                    .filter(pk__in=list(pks))
                    .values_list("pk", flat=True)
                )
                orphans += [doc_id for pk, doc_id in pks.items() if pk not in existing]
        except NotFoundError:
            return 0, []  # no index yet

        removed = 0
        errors = []
        for ok, item in streaming_bulk(
            cls._meta.es,
            (
                {"_op_type": "delete", "_index": cls._meta.index, "_id": doc_id}
                for doc_id in orphans
            ),
            chunk_size=batch_size,
            raise_on_error=False,
        ):
            if ok or item["delete"].get("status") == 404:
                removed += 1
            else:
                errors.append(item)
        return removed, errors

    def bulk_update(cls, instances, chunk_size=500, remove=()):
        """Index or delete many instances with the bulk API.

        Like calling :meth:`update` on each, sending the same signals, but
        in batches of ``chunk_size``. Instances in ``remove`` are deleted
        whatever ``indexable()`` says. Returns ``(indexed, deleted, errors)``
        where ``errors`` lists the failed bulk items.
        """
        index = cls._meta.index
        pending: deque = deque()

        def actions():
            for instance, forced in chain(
                ((i, False) for i in instances), ((i, True) for i in remove)
            ):
                indexer = cls(instance)
                if not forced and indexer.indexable():
                    pre_index.send(sender=indexer, instance=instance)
                    pending.append((indexer, "index"))
                    yield {
                        "_op_type": "index",
                        "_index": index,
                        "_id": indexer.doc_id,
                        "_source": indexer.document(),
                    }
                else:
                    pre_delete.send(sender=indexer, instance=instance)
                    pending.append((indexer, "delete"))
                    yield {"_op_type": "delete", "_index": index, "_id": indexer.doc_id}

        indexed = deleted = 0
        errors = []
        for ok, item in streaming_bulk(
            cls._meta.es, actions(), chunk_size=chunk_size, raise_on_error=False
        ):
            indexer, op = pending.popleft()
            # Deleting a document that was never indexed is fine
            if not ok and not (op == "delete" and item[op].get("status") == 404):
                errors.append(item)
            elif op == "index":
                indexed += 1
                post_index.send(sender=indexer, instance=indexer.instance)
            else:
                deleted += 1
                post_delete.send(sender=indexer, instance=indexer.instance)
        return indexed, deleted, errors

    def drop(cls):
        """Delete the index and every document in it."""
        mapping_pre_delete.send(sender=cls, index=cls._meta.index)
        cls._meta.es.indices.delete(index=cls._meta.index, ignore_unavailable=True)
        mapping_post_delete.send(sender=cls, index=cls._meta.index)


class IndexOptions:
    meta: Any
    model: Any

    def __init__(self, name, bases, attrs):
        # A subclass without its own Meta keeps its parent's; to change one
        # option, use ``class Meta(ParentIndex.Meta)``.
        meta = attrs.pop("Meta", None)
        if meta is None:
            meta = next((b._meta.meta for b in bases if isinstance(b, IndexMeta)), None)
        self.meta = meta

        self.model = getattr(meta, "model", None)
        self.fields = getattr(meta, "fields", [])
        self.exclude = getattr(meta, "exclude", [])

        # Without Meta.client/Meta.index these follow the settings, read
        # on use (see the properties below)
        self._client = getattr(meta, "client", None)
        self._index = getattr(meta, "index", None)

        # Elasticsearch no longer has mapping types; kept for code that reads
        # it. Defaults to the snake-cased class name.
        self.doc_type = getattr(
            meta, "doc_type", re.sub(r"(.)([A-Z])", r"\1_\2", name).lower()
        )

    @property
    def es(self):
        return self._client or default_client()

    @property
    def index(self):
        return self._index or default_index(self.model)


class BaseModelIndex:
    # Populated by ``IndexMeta`` when the concrete indexer class is created.
    _meta: ClassVar["IndexOptions"]
    fields: ClassVar[dict[str, Any]]
    registry: ClassVar[dict[Any, Any]]

    def __init__(self, instance=None):
        self.instance = instance
        self.doc_id = None
        if instance is not None:
            # Read now: Django clears the pk once a delete completes, which
            # is before an on-commit delete runs
            self.doc_id = self.clean_id()

    @cached_property
    def record(self):
        """The cleaned field values. Built on first use, so a delete, which
        only needs the id, never reads fields of a row that is gone."""
        record: dict[str, Any] = {}
        if self.instance is None:
            return record
        self._load_deferred()
        # A ``clean_<field>`` method wins over the model attribute
        for field in self.fields:
            clean_func = getattr(self, f"clean_{field}", None)
            if callable(clean_func):
                record[field] = clean_func()
            else:
                record[field] = getattr(self.instance, field, None)
        return record

    def _load_deferred(self):
        # An instance from .only()/.defer() would otherwise load each
        # missing field with its own query
        deferred = self.instance.get_deferred_fields() & set(self.fields)
        if deferred:
            self.instance.refresh_from_db(fields=sorted(deferred))

    def clean_id(self):
        return self.instance.pk

    def indexable(self):
        """Return False to keep this instance out of the index."""
        return True

    def update(self):
        """Index the instance, or remove it if it is no longer indexable."""
        if self.indexable():
            self.save()
        else:
            self.delete()

    def timestamp(self):
        return datetime.now(UTC)

    def document(self):
        """The document sent to Elasticsearch: the cleaned fields plus an
        indexing ``timestamp``, unless the model sets one."""
        document = dict(self.record)
        if document.get("timestamp") is None:
            # A ``timestamp = Date()`` field declared on the indexer shadows
            # the method
            stamp = self.timestamp
            document["timestamp"] = stamp() if callable(stamp) else datetime.now(UTC)
        return document

    def save(self):
        pre_index.send(sender=self, instance=self.instance)

        self._meta.es.index(
            index=self._meta.index,
            id=self.doc_id,
            document=self.document(),
        )

        post_index.send(sender=self, instance=self.instance)

    def delete(self):
        pre_delete.send(sender=self, instance=self.instance)

        try:
            self._meta.es.delete(
                index=self._meta.index,
                id=self.doc_id,
            )
        except NotFoundError:
            # Never indexed, or already gone
            pass

        post_delete.send(sender=self, instance=self.instance)

    @classmethod
    def search(cls, es=None, index=None):
        return Search(
            using=es or cls._meta.es,
            index=index or cls._meta.index,
        )


class ModelIndex(BaseModelIndex, metaclass=IndexMeta):
    pass
