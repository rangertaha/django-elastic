"""Map Django models to Elasticsearch documents and index them."""

import json
import logging
import re
from collections import deque
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache, cached_property
from itertools import batched, chain
from typing import Any, ClassVar

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.signals import setting_changed
from django.db import models, router
from django.dispatch import receiver
from django.utils import timezone
from elasticsearch import BadRequestError, Elasticsearch, NotFoundError
from elasticsearch.dsl import (
    Boolean,
    Date,
    Double,
    Field,
    Keyword,
    Long,
    Mapping,
    Search,
    Text,
    UnsignedLong,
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

logger = logging.getLogger("delastic")


def doc_id_for(pk):
    """The default document id for a primary key: the pk itself (as a
    string, unless it's an int), or for a composite pk the JSON list of its
    values, which Django's ``CompositePrimaryKey.to_python()`` reads back
    (``"1,x"`` would be ambiguous)."""
    if pk is None:
        return None  # unsaved: no document
    if isinstance(pk, tuple):
        return json.dumps([doc_id_for(part) for part in pk], default=str)
    if isinstance(pk, (int, str)):
        return pk
    if isinstance(pk, datetime):
        # The row comes back in UTC; an instance may hold another zone
        if timezone.is_naive(pk) and settings.USE_TZ:
            # As Django stores a naive value: in TIME_ZONE, whatever zone
            # is active
            pk = timezone.make_aware(pk, timezone.get_default_timezone())
        if timezone.is_aware(pk):
            pk = pk.astimezone(UTC)
        return str(pk)
    if isinstance(pk, Decimal):
        # One spelling for 1.5 and 1.50, as the database returns either
        return format(pk.normalize(), "f")
    # UUID, dates: the bulk API's JSON and a single request's URL would
    # spell them differently
    return str(pk)


def _pk_value(model, value):
    """``value`` as ``model``'s pk: "1" from a form or a document id is 1,
    and a composite pk is a tuple, as ``instance.pk`` gives it."""
    pk = model._meta.pk
    if hasattr(pk, "fields"):  # composite
        if isinstance(value, str):
            value = json.loads(value)  # a document id
        return tuple(
            _field_value(field, part)
            for field, part in zip(pk.fields, value, strict=True)
        )
    return _field_value(pk, value)


def _field_value(field, value):
    """``value`` converted by ``field``: "1" is 1, a hex string a UUID."""
    return field.to_python(value)


# (client id, index) pairs known to exist; see IndexMeta.ensure_index()
_known_indexes: set[tuple[int, str]] = set()


def _usable_id(doc_id):
    # Elasticsearch has no document with an empty id: index() would make
    # up a random one, and bulk and delete refuse it
    return doc_id is not None and doc_id != ""


def _empty_id_error(indexer):
    return {
        "index": {
            "_id": indexer.doc_id,
            "error": (
                f"{indexer.instance._meta.label} {indexer.instance.pk!r} has an "
                "empty document id, which Elasticsearch doesn't allow"
            ),
        }
    }


def all_rows(model, using=None):
    """Every row of ``model``, past any manager: a filtering default or
    base manager (soft delete) must not hide rows from the sync."""
    return models.QuerySet(model, using=using)


@cache
def default_client():
    """The Elasticsearch client shared by every indexer that doesn't set
    ``Meta.client``, built from the project settings on first use."""
    options = get_settings()["options"]
    if "cloud_id" in options or "hosts" in options:
        # Elastic Cloud, or hosts given as client options: no ``hosts``
        return Elasticsearch(**options)
    return Elasticsearch(hosts=elastic_hosts(), **options)


@receiver(setting_changed)
def _reset_default_client(setting, **kwargs):
    if setting == "DJANGO_ELASTIC":
        default_client.cache_clear()
        _known_indexes.clear()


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
    # Up to 2**64 - 1 on MySQL
    (models.PositiveBigIntegerField, UnsignedLong),
    # Integers are long: IntegerField holds more than 32 bits on SQLite and
    # Oracle, PositiveIntegerField up to 2**32 - 1 on MySQL
    (models.IntegerField, Long),
    (models.BigIntegerField, Long),
    (models.AutoField, Long),
    (models.BigAutoField, Long),
    (models.SmallAutoField, Long),
    # Python floats are 64-bit; Elasticsearch's float is 32-bit
    (models.FloatField, Double),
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
        from .tasks import connect_deletes  # tasks imports this module

        connect_deletes(model)

    def _wanted(cls, name):
        """Whether a field passes the ``Meta.fields``/``Meta.exclude`` filter."""
        fields = cls._meta.fields
        if fields and fields != "__all__" and name not in fields:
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
        """Every indexer whose documents a save of ``model`` can change: the
        concrete model's and its proxies', those of multi-table parents (a
        child's save writes the parent's row) and of multi-table children
        (they inherit the parent's columns)."""
        concrete = model._meta.concrete_model
        tables = {concrete, *model._meta.get_parent_list()}
        return [
            indexer
            for registered, indexer in cls.registry.items()
            if registered._meta.concrete_model in tables
            or concrete in registered._meta.get_parent_list()
        ]

    def pks_from(cls, model, pks, using=None):
        """This indexer's pks for rows of ``model`` with ``pks``. They differ
        across multi-table inheritance with more than one parent: a child
        row's pk is its first parent's, and the parent link holds the rest."""
        target = cls._meta.model._meta.concrete_model
        source = model._meta.concrete_model
        pks = list(pks)
        if target is source or not pks:
            return pks
        using = using or router.db_for_write(source)
        if target in source._meta.get_parent_list():
            link = source._meta.get_ancestor_link(target)
            return list(
                all_rows(source, using)
                .filter(pk__in=pks)
                .values_list(link.attname, flat=True)
            )
        if source in target._meta.get_parent_list():
            link = target._meta.get_ancestor_link(source)
            return list(
                all_rows(target, using)
                .filter(**{f"{link.attname}__in": pks})
                .values_list("pk", flat=True)
            )
        return pks

    def indexers_for_delete(cls, model):
        """Indexers whose documents a delete of a ``model`` row removes: its
        concrete model's and its proxies'. A multi-table parent row is
        signalled separately, as the parent class, when it is deleted too,
        and stays (with its documents) after ``delete(keep_parents=True)``;
        a child row is signalled as the child."""
        concrete = model._meta.concrete_model
        return [
            indexer
            for registered, indexer in cls.registry.items()
            if registered._meta.concrete_model is concrete
        ]

    def indexers_for_instance(cls, instance):
        """Indexers for a deleted ``instance``; see ``indexers_for_delete``."""
        return [
            indexer(instance) for indexer in cls.indexers_for_delete(type(instance))
        ]

    def init(cls):
        """Create the index, or update its mapping if it already exists."""
        mapping_pre_index.send(sender=cls, mapping=cls.mapping)
        try:
            cls.mapping.save(cls._meta.index, using=cls._meta.es)
        except BadRequestError as error:
            # save() checks for the index, then creates it. If another
            # process (a parallel deploy) created it in between, update it
            if error.error != "resource_already_exists_exception":
                raise
            cls.mapping.save(cls._meta.index, using=cls._meta.es)
        mapping_post_index.send(sender=cls, mapping=cls.mapping)

    def sync_row(cls, pk, using=None):
        """One row's :meth:`sync_rows`, with single requests instead of the
        bulk API."""
        model = cls._meta.model
        pk = _pk_value(model, pk)  # "1", hit.meta.id
        # The primary: a replica may not have the commit that got us here
        using = using or router.db_for_write(model)
        row = model._default_manager.using(using).filter(pk=pk).first()
        if row is not None:
            cls(row).update()
            return
        hidden = all_rows(model, using).filter(pk=pk).first()
        if hidden is not None:
            cls(hidden).delete()

    def sync_rows(cls, pks, using=None, batch_size=500, delete_missing=False):
        """Bring the documents for ``pks`` in line with the database.

        Rows are read fresh, through the model's default manager: those it
        returns are indexed (or removed if not indexable), and rows it hides,
        e.g. soft-deleted ones, are removed. Pks with no row at all are left
        alone, since their delete signal removes them, unless
        ``delete_missing`` (for pks changed by ``QuerySet.update()``); that
        needs the default ``clean_id``.
        """
        model = cls._meta.model
        # Compare like with like: "1" from a form or hit.meta.id is pk 1
        pks = [_pk_value(model, pk) for pk in pks]
        indexed = deleted = 0
        errors: list[Any] = []
        using = using or router.db_for_write(model)
        for batch in batched(pks, batch_size):
            rows = list(model._default_manager.using(using).filter(pk__in=batch))
            # Compared in the database: a naive datetime or a differently
            # cased string may be the same row without being == in Python
            hidden = list(
                all_rows(model, using)
                .filter(pk__in=batch)
                .exclude(pk__in=[row.pk for row in rows])
            )
            i, d, e = cls.bulk_update(rows, chunk_size=batch_size, remove=hidden)
            indexed, deleted, errors = indexed + i, deleted + d, errors + e
            present = {doc_id_for(row.pk) for row in [*rows, *hidden]}
            missing = [pk for pk in batch if doc_id_for(pk) not in present]
            if delete_missing and missing:
                if cls.clean_id is BaseModelIndex.clean_id:
                    d, e = cls._delete_ids(
                        [doc_id_for(pk) for pk in missing], batch_size
                    )
                    deleted, errors = deleted + d, errors + e
                else:
                    # The document ids can't be worked out from a pk alone
                    logger.warning(
                        "%s overrides clean_id, so the documents of %d "
                        "missing row(s) were left in %s; rebuild the index "
                        "to remove them.",
                        cls.__name__,
                        len(missing),
                        cls._meta.index,
                    )
        return indexed, deleted, errors

    def _delete_ids(cls, doc_ids, batch_size=500):
        """Bulk-delete documents by id; a missing one counts as deleted.
        Sends ``pre_delete``/``post_delete`` with ``instance=None``, since
        the row is gone; ``indexer.doc_id`` (and ``doc_id``) name the
        document."""
        removed = 0
        errors = []
        pending: deque = deque()

        def actions():
            for doc_id in doc_ids:
                indexer = cls()
                indexer.doc_id = doc_id
                pre_delete.send(
                    sender=cls, instance=None, indexer=indexer, doc_id=doc_id
                )
                pending.append(indexer)
                yield {"_op_type": "delete", "_index": cls._meta.index, "_id": doc_id}

        for ok, item in streaming_bulk(
            cls._meta.es, actions(), chunk_size=batch_size, raise_on_error=False
        ):
            indexer = pending.popleft()
            if ok or item["delete"].get("status") == 404:
                removed += 1
                post_delete.send(
                    sender=cls,
                    instance=None,
                    indexer=indexer,
                    doc_id=indexer.doc_id,
                )
            else:
                errors.append(item)
        return removed, errors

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
        # The primary: on a lagging replica a new row would look deleted
        using = using or router.db_for_write(model)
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
                        pk = _pk_value(model, doc_id)
                        if str(doc_id_for(pk)) != doc_id:
                            # Another spelling of a live row's id (an older
                            # version's "1.50" for 1.5): a stale duplicate
                            orphans.append(doc_id)
                            continue
                        pks[pk] = doc_id
                    except (ValidationError, ValueError, TypeError, ArithmeticError):
                        orphans.append(doc_id)
                existing = set(
                    model._default_manager.using(using)
                    .filter(pk__in=list(pks))
                    .values_list("pk", flat=True)
                )
                orphans += [doc_id for pk, doc_id in pks.items() if pk not in existing]
        except NotFoundError:
            return 0, []  # no index yet

        return cls._delete_ids(orphans, batch_size)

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
                try:
                    indexer = cls(instance)
                    if not _usable_id(indexer.doc_id):
                        errors.append(_empty_id_error(indexer))
                        continue
                    index_it = not forced and indexer.indexable()
                    if index_it:
                        pre_index.send(sender=cls, instance=instance, indexer=indexer)
                        document = indexer.document()
                except Exception as error:
                    # One bad row (a failing clean_<field>) is reported, not
                    # the end of the whole run
                    logger.exception("Could not index %r", instance)
                    errors.append(
                        {
                            "index": {
                                "_id": getattr(instance, "pk", None),
                                "error": repr(error),
                            }
                        }
                    )
                    continue
                if index_it:
                    pending.append((indexer, "index"))
                    yield {
                        "_op_type": "index",
                        "_index": index,
                        "_id": indexer.doc_id,
                        "_source": document,
                    }
                else:
                    pre_delete.send(sender=cls, instance=instance, indexer=indexer)
                    pending.append((indexer, "delete"))
                    yield {"_op_type": "delete", "_index": index, "_id": indexer.doc_id}

        indexed = deleted = 0
        errors: list[Any] = []
        cls.ensure_index()
        for ok, item in streaming_bulk(
            cls._meta.es, actions(), chunk_size=chunk_size, raise_on_error=False
        ):
            indexer, op = pending.popleft()
            # Deleting a document that was never indexed is fine
            if not ok and not (op == "delete" and item[op].get("status") == 404):
                errors.append(item)
            elif op == "index":
                indexed += 1
                post_index.send(sender=cls, instance=indexer.instance, indexer=indexer)
            else:
                deleted += 1
                post_delete.send(sender=cls, instance=indexer.instance, indexer=indexer)
        return indexed, deleted, errors

    def ensure_index(cls):
        """Create the index with its mapping if it doesn't exist yet, so a
        write never makes Elasticsearch guess the mapping. Checked once per
        index and process."""
        key = (id(cls._meta.es), cls._meta.index)
        if key in _known_indexes:
            return
        if not cls._meta.es.indices.exists(index=cls._meta.index):
            cls.init()
        _known_indexes.add(key)

    def drop(cls):
        """Delete the index and every document in it."""
        mapping_pre_delete.send(sender=cls, index=cls._meta.index)
        cls._meta.es.indices.delete(index=cls._meta.index, ignore_unavailable=True)
        _known_indexes.discard((id(cls._meta.es), cls._meta.index))
        mapping_post_delete.send(sender=cls, index=cls._meta.index)


class IndexOptions:
    meta: Any
    model: Any

    def __init__(self, name, bases, attrs):
        # A subclass without its own Meta keeps its parent's; to change one
        # option, use ``class Meta(ParentIndex.Meta)``.
        meta = attrs.get("Meta")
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
    ensure_index: ClassVar[Any]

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
        # A ``clean_<field>`` method wins over the model attribute.
        # ``clean_id`` is the document-id hook, so a model's own ``id``
        # field keeps its value; without one, ``id`` is the document id
        has_id = hasattr(self.instance, "id")
        for field in self.fields:
            clean_func = (
                None
                if field == "id" and has_id
                else getattr(self, f"clean_{field}", None)
            )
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
        # Normalised, so an instance built with pk "1.5" or a hex UUID
        # string gets the id the saved row got
        return doc_id_for(_pk_value(type(self.instance), self.instance.pk))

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
        # A mapped ``timestamp`` column of the model is its data, null or not
        model = self._meta.model
        model_field = "timestamp" in self.fields and any(
            f.name == "timestamp" and f.concrete
            for f in (model._meta.get_fields() if model is not None else ())
        )
        if not model_field and document.get("timestamp") is None:
            # A ``timestamp = Date()`` field declared on the indexer shadows
            # the method
            stamp = self.timestamp
            document["timestamp"] = stamp() if callable(stamp) else datetime.now(UTC)
        return document

    def save(self):
        if not _usable_id(self.doc_id):
            logger.warning(_empty_id_error(self)["index"]["error"])
            return
        type(self).ensure_index()
        pre_index.send(sender=type(self), instance=self.instance, indexer=self)

        self._meta.es.index(
            index=self._meta.index,
            id=self.doc_id,
            document=self.document(),
        )

        post_index.send(sender=type(self), instance=self.instance, indexer=self)

    def delete(self):
        if not _usable_id(self.doc_id):
            return  # never indexed
        pre_delete.send(sender=type(self), instance=self.instance, indexer=self)

        try:
            self._meta.es.delete(
                index=self._meta.index,
                id=self.doc_id,
            )
        except NotFoundError:
            # Never indexed, or already gone
            pass

        post_delete.send(sender=type(self), instance=self.instance, indexer=self)

    @classmethod
    def search(cls, es=None, index=None):
        return Search(
            using=es or cls._meta.es,
            index=index or cls._meta.index,
        )


class ModelIndex(BaseModelIndex, metaclass=IndexMeta):
    pass
