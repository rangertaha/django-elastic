"""Search view backed by an indexer's Elasticsearch index."""

from functools import cached_property

from django.core.exceptions import ImproperlyConfigured
from django.core.paginator import Paginator
from django.http import HttpResponseBadRequest
from django.views.generic import ListView
from elasticsearch import BadRequestError, NotFoundError
from elasticsearch.dsl import Q

# Spellings a boolean filter accepts, besides Elasticsearch's own true/false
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


class SearchPaginator(Paginator):
    """Paginator over an ``elasticsearch.dsl.Search``.

    Elasticsearch refuses to page past ``index.max_result_window`` hits
    (10,000 by default), so the count is capped there and later pages are
    out of range (a 404 in ``SearchView``) instead of a server error.
    """

    max_results = 10_000

    @cached_property
    def count(self):
        if isinstance(self.object_list, list):
            return len(self.object_list)  # no index yet; see SearchView.get()
        search = self.object_list
        body = search.to_dict()
        if any(key in body for key in ("post_filter", "min_score", "collapse")):
            # The count API ignores these; ask a size-0 search instead
            response = search.extra(size=0, track_total_hits=True).execute()
            total = response.hits.total.value
        else:
            total = search.count()
        return min(total, self.max_results)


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
    #: GET parameters that become filters, e.g. ``?tag=x``; see
    #: ``filter_query()``
    filter_fields: list[str] = []
    #: Default sort, passed to ``Search.sort()`` (a field name or a list of
    #: them); relevance when empty. ``get_ordering()`` overrides it.
    ordering: list[str] | str = []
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

        A ``match`` query, so a ``text`` field matches all of the value's
        words and other fields match the exact value. It is ``lenient``: a
        value the field can't hold (``?year=abc``, a malformed date) matches
        nothing instead of failing the whole search.
        """
        spec = self.get_indexer().fields.get(name, {})
        field_type = spec.get("type")
        query = {"query": value, "lenient": True}
        if field_type == "text":
            query["operator"] = "and"
        elif field_type == "boolean":
            query["query"] = _BOOLEANS.get(value.lower(), value)
        return Q("match", **{name: query})

    def get_search(self):
        """The base ``Search``; override to add aggregations or highlighting."""
        return self.get_indexer().search()

    def get_queryset(self):
        search = self.get_search()
        query = self.get_query()
        if query:
            search = search.query(
                "multi_match",
                query=query,
                fields=self.get_search_fields(),
                lenient=True,
            )
        for name, value in self.get_filters().items():
            search = search.filter(self.filter_query(name, value))
        ordering = self.get_ordering()
        if ordering:
            if isinstance(ordering, str):
                ordering = (ordering,)
            search = search.sort(*ordering)
        return search

    def get(self, request, *args, **kwargs):
        try:
            return super().get(request, *args, **kwargs)
        except BadRequestError as error:
            # Too many words in ?q= (or a text filter) for the cluster's
            # clause limit: the request's fault, not a server error
            if "maxClauseCount" not in str(error.info):
                raise
            return HttpResponseBadRequest("The search query is too long.")
        except NotFoundError as error:
            if error.error != "index_not_found_exception":
                raise
            # Nothing indexed yet (or the index is being rebuilt): no hits
            self.object_list = []
            return self.render_to_response(self.get_context_data())

    def paginate_queryset(self, queryset, page_size):
        paginator, page, hits, is_paginated = super().paginate_queryset(
            queryset, page_size
        )
        # Run the search here rather than while the template renders, so
        # errors reach get()
        if not isinstance(hits, list):
            page.object_list = hits = hits.execute()
        return paginator, page, hits, is_paginated

    def get_paginator(self, *args, **kwargs):
        paginator = super().get_paginator(*args, **kwargs)
        paginator.max_results = self.max_results
        return paginator

    def get_context_data(self, **kwargs):
        unpaginated = self.get_paginate_by(self.object_list) is None
        if unpaginated and not isinstance(self.object_list, list):
            # Unpaginated: run the search now too (see paginate_queryset)
            # (up to max_results hits, not Elasticsearch's default 10)
            hits = self.object_list[: self.max_results]
            kwargs.setdefault("object_list", hits.execute())
        context = super().get_context_data(**kwargs)
        context["query"] = self.get_query()
        context["query_param"] = self.query_param
        context["filters"] = self.get_filters()
        return context
