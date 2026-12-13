"""Tests for delastic.views.SearchView (Elasticsearch mocked)."""

from unittest import mock

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory

from delastic.views import SearchView
from tests.testapp.indexers import ArticleIndex


class ArticleSearch(SearchView):
    indexer = ArticleIndex
    filter_fields = ["category"]
    paginate_by = 2


def _response(*titles):
    hits = [
        {
            "_index": "test-articles",
            "_id": str(i),
            "_score": 1.0,
            "_source": {"title": t},
        }
        for i, t in enumerate(titles, 1)
    ]
    return mock.Mock(body={"hits": {"total": {"value": len(hits)}, "hits": hits}})


def _get(view, es_client, query="", count=0, hits=()):
    es_client.count.return_value = {"count": count}
    es_client.search.return_value = _response(*hits)
    request = RequestFactory().get("/search/", query)
    return view.as_view()(request)


def _search_body(es_client):
    return es_client.search.call_args.kwargs["body"]


def test_query_matches_text_fields(es_client):
    response = _get(ArticleSearch, es_client, {"q": "django"}, count=1, hits=["A"])
    response.render()

    query = _search_body(es_client)["query"]["multi_match"]
    assert query["query"] == "django"
    assert set(query["fields"]) == {"title", "desc"}
    assert response.context_data["query"] == "django"
    assert [h.title for h in response.context_data["hits"]] == ["A"]
    assert b"title" in response.content


def test_no_query_lists_everything(es_client):
    _get(ArticleSearch, es_client, count=0).render()
    assert "query" not in _search_body(es_client)


def test_filters_and_pagination(es_client):
    response = _get(
        ArticleSearch,
        es_client,
        {"category": "tech", "page": "2"},
        count=5,
        hits=["C", "D"],
    )
    response.render()

    body = _search_body(es_client)
    assert body["query"]["bool"]["filter"] == [
        {"match": {"category": {"query": "tech", "lenient": True}}}
    ]
    assert (body["from"], body["size"]) == (2, 2)
    assert response.context_data["filters"] == {"category": "tech"}
    assert response.context_data["paginator"].num_pages == 3


def test_explicit_search_fields_and_ordering(es_client):
    class Sorted(ArticleSearch):
        search_fields = ["title^2"]
        ordering = ["-created"]

    _get(Sorted, es_client, {"q": "x"}).render()
    body = _search_body(es_client)
    assert body["query"]["multi_match"]["fields"] == ["title^2"]
    assert body["sort"] == [{"created": {"order": "desc"}}]


def test_missing_indexer_is_a_config_error():
    request = RequestFactory().get("/search/")
    with pytest.raises(ImproperlyConfigured):
        SearchView.as_view()(request)
