Views
=====

:class:`~delastic.views.SearchView` is a ``ListView`` whose results come from
Elasticsearch, paginated by Elasticsearch, without touching the database.

.. code-block:: python

    from delastic.views import SearchView

    class ArticleSearch(SearchView):
        indexer = ArticleIndex
        search_fields = ["title^2", "desc"]
        filter_fields = ["category"]
        ordering = ["-created"]
        paginate_by = 20
        template_name = "news/search.html"

``/search/?q=django&category=tech&page=2`` runs a ``multi_match`` query for
"django" over ``search_fields``, adds a ``term`` filter on ``category``, and
returns the second page. A filter on a ``text`` field matches all the words
of the value, since a ``term`` filter never matches analyzed text. Values
for number, boolean and date fields are checked first; one that isn't
valid (``?views=abc``) matches nothing rather than failing the search.
Override :meth:`~delastic.views.SearchView.filter_query` for anything else.

The default template lists each hit's fields with the ``hit_fields`` filter
from ``{% load delastic %}``.

The template gets ``hits`` (Elasticsearch hits: ``hit.title``,
``hit.meta.id``, ``hit.meta.score``), the usual ``page_obj``, ``paginator``
and ``is_paginated``, plus ``query``, ``query_param`` and ``filters``. A
plain default template is shipped at ``delastic/search.html``.

Elasticsearch won't page past ``index.max_result_window`` hits (10,000 by
default), so paging stops there and later pages return a 404. If you raised
that index setting, set ``max_results`` on the view to match.

Override :meth:`~delastic.views.SearchView.get_search` to add aggregations,
highlighting or anything else ``elasticsearch.dsl.Search`` supports.

.. autoclass:: delastic.views.SearchView
   :members: get_search, get_queryset, get_filters, get_search_fields
