"""Search view backed by an indexer's Elasticsearch index."""

from datetime import date, datetime
from functools import cached_property

from django.core.exceptions import ImproperlyConfigured
from django.core.paginator import Paginator
from django.views.generic import ListView
from elasticsearch.dsl import Q

_INTEGER_TYPES = {"integer", "long", "short", "byte", "unsigned_long"}
_FLOAT_TYPES = {"float", "double", "half_float", "scaled_float"}
_BOOLEANS = {
    "true": True,
    "1": True,
    "yes": True,
    "on": True,
    "false": False,
    "0": False,
    "no": False,
    "off": False,
}


def _coerce(field_type, value):
    """Convert a query-string value for a field type; ValueError if it
    can't be one."""
    if field_type in _INTEGER_TYPES:
        return int(value)
    if field_type in _FLOAT_TYPES:
        return float(value)
    if field_type == "boolean":
        try:
            return _BOOLEANS[value.lower()]
        except KeyError:
            raise ValueError(value) from None
    if field_type == "date":
        try:
            date.fromisoformat(value)
        except ValueError:
            datetime.fromisoformat(value)
    return value


class SearchPaginator(Paginator):
    """Paginator over an ``elasticsearch.dsl.Search``.

    Elasticsearch refuses to page past ``index.max_result_window`` hits
    (10,000 by default), so the count is capped there and later pages are
    out of range (a 404 in ``SearchView``) instead of a server error.
    """

    max_results = 10_000

    @cached_property
    def count(self):
        return min(self.object_list.count(), self.max_results)


class SearchView(ListView):
    """List the documents matching a query string, paginated by
    Elasticsearch rather than the database.

    ``object_list`` holds Elasticsearch hits, so templates read the indexed
    fields (``hit.title``) and ``hit.meta.id`` / ``hit.meta.score``.

    Example::

        class ArticleSearch(SearchView):
            indexer = ArticleIndex
            filter_fields = ["category"]
            template_name = "news/search.html"
    """

    #: The ``ModelIndex`` subclass to search
    indexer = None
    #: GET parameter holding the query text
    query_param = "q"
    #: Fields the query text is matched against; defaults to every text
    #: and keyword field in the indexer's mapping
    search_fields: list[str] | None = None
    #: GET parameters that become exact ``term`` filters, e.g. ``?tag=x``
    filter_fields: list[str] = []
    #: Default sort, passed to ``Search.sort()``; relevance when empty
    ordering: list[str] = []
    paginate_by = 20
    paginator_class = SearchPaginator
    #: Highest result reachable by paging; match the index's
    #: ``max_result_window`` if you raised it
    max_results = SearchPaginator.max_results
    template_name = "delastic/search.html"
    context_object_name = "hits"

    def get_indexer(self):
        if self.indexer is None:
            raise ImproperlyConfigured(
                f"{type(self).__name__} is missing the 'indexer' attribute."
            )
        return self.indexer

    def get_query(self):
        return self.request.GET.get(self.query_param, "").strip()

    def get_search_fields(self):
        if self.search_fields is not None:
            return self.search_fields
        fields = self.get_indexer().fields
        return [
            name
            for name, spec in fields.items()
            if spec.get("type") in ("text", "keyword")
        ]

    def get_filters(self):
        """The ``filter_fields`` present in the request, as ``{field: value}``."""
        return {
            name: value
            for name in self.filter_fields
            if (value := self.request.GET.get(name, "").strip())
        }

    def filter_query(self, name, value):
        """The filter for one ``filter_fields`` value.

        A ``text`` field gets a ``match`` on all of the value's words, since
        a ``term`` never matches analyzed text. Numbers, booleans and dates
        are checked first: a value Elasticsearch couldn't parse would fail
        the whole search, so it matches nothing instead.
        """
        field_type = self.get_indexer().fields.get(name, {}).get("type")
        if field_type == "text":
            return Q("match", **{name: {"query": value, "operator": "and"}})
        try:
            value = _coerce(field_type, value)
        except ValueError:
            return Q("match_none")
        return Q("term", **{name: value})

    def get_search(self):
        """The base ``Search``; override to add aggregations or highlighting."""
        return self.get_indexer().search()

    def get_queryset(self):
        search = self.get_search()
        query = self.get_query()
        if query:
            search = search.query(
                "multi_match", query=query, fields=self.get_search_fields()
            )
        for name, value in self.get_filters().items():
            search = search.filter(self.filter_query(name, value))
        if self.ordering:
            search = search.sort(*self.ordering)
        return search

    def get_paginator(self, *args, **kwargs):
        paginator = super().get_paginator(*args, **kwargs)
        paginator.max_results = self.max_results
        return paginator

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["query"] = self.get_query()
        context["query_param"] = self.query_param
        context["filters"] = self.get_filters()
        return context
