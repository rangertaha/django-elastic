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
"django" over ``search_fields`` (default: every text and keyword field), adds
a filter on ``category``, and returns the second page. A filter on a
``text`` field matches all the words of the value; on other fields it
matches the exact value. Filters are lenient ``match`` queries, so
Elasticsearch parses each value with the field's own type and date
``format``: one it can't (``?views=abc``, ``?ratio=nan``,
``?day=2024-02-30``) matches nothing rather than failing the search. The
``?q=`` query is lenient too, so ``search_fields`` may include number or
date fields. Boolean filters also accept ``yes``/``no``, ``on``/``off`` and
``1``/``0``. A query with more words than the cluster's clause limit
(``indices.query.bool.max_clause_count``) gets a 400 response. The search
runs in the view, not while the template renders. With
``paginate_by = None`` the view lists up to ``max_results`` hits. Before the
index exists (nothing saved yet, or during ``create_elastic_mapping
--delete``) it shows no results. Page counts take a ``post_filter`` or ``min_score``
from ``get_search()`` into account; with ``collapse`` they count documents,
not groups.

The view is usually public, so mind what it can reveal. ``?q=`` searches
every text and keyword field unless ``search_fields`` says otherwise, and the
default template shows every indexed field: anyone could test whether some
document holds a given email address or token. Index only what may be shown
(``Meta.fields`` / ``Meta.exclude``), or set ``search_fields`` and use your
own template.

``ordering`` may be a field name or a list, and ``get_ordering()`` overrides
it, as with ``ListView``.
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
