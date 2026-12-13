"""Tests against a real Elasticsearch cluster.

Skipped unless ``DELASTIC_ES_URL`` points at one, e.g.::

    DELASTIC_ES_URL=http://localhost:9200 pytest tests/test_integration.py

With ``DELASTIC_ES_REQUIRED`` set (as in CI) they fail instead of skipping.

Every index they touch starts with ``delastic-it-`` and is deleted after.
"""

import datetime
import os
import uuid
from decimal import Decimal
from io import StringIO
from unittest import mock

import pytest
from django.core.management import CommandError, call_command
from django.db import transaction
from django.test import RequestFactory
from elasticsearch import Elasticsearch
from elasticsearch.dsl import Keyword

from delastic.indexer import ModelIndex
from delastic.views import SearchView
from tests.testapp.indexers import ArticleIndex, StoryIndex
from tests.testapp.models import Article, Story, Typed

ES_URL = os.environ.get("DELASTIC_ES_URL")

pytestmark = [
    pytest.mark.skipif(
        not ES_URL and not os.environ.get("DELASTIC_ES_REQUIRED"),
        reason="DELASTIC_ES_URL not set",
    ),
    pytest.mark.django_db(transaction=True),
]

PREFIX = "delastic-it-"


def _drop_test_indexes(client):
    # Elasticsearch refuses wildcard deletes by default, so name each one
    names = list(client.indices.get(index=f"{PREFIX}*", expand_wildcards="all"))
    if names:
        client.indices.delete(index=",".join(names))


@pytest.fixture
def es():
    assert ES_URL, "DELASTIC_ES_REQUIRED is set but DELASTIC_ES_URL is not"
    client = Elasticsearch(ES_URL, request_timeout=30)
    _drop_test_indexes(client)
    patches = [
        mock.patch.object(ArticleIndex._meta, "_client", client),
        mock.patch.object(ArticleIndex._meta, "_index", f"{PREFIX}articles"),
        mock.patch.object(StoryIndex._meta, "_client", client),
        mock.patch.object(StoryIndex._meta, "_index", f"{PREFIX}stories"),
    ]
    for p in patches:
        p.start()
    call_command("create_elastic_mapping", stdout=StringIO())
    yield client
    for p in patches:
        p.stop()
    _drop_test_indexes(client)
    client.close()


def _docs(es, index):
    es.indices.refresh(index=index)
    hits = es.search(index=index, size=100)["hits"]["hits"]
    return {int(h["_id"]): h["_source"] for h in hits}


def test_mapping_is_created(es):
    props = es.indices.get_mapping(index=f"{PREFIX}articles")[f"{PREFIX}articles"][
        "mappings"
    ]["properties"]
    assert props["title"] == {"type": "text", "analyzer": "keyword"}
    assert props["created"]["type"] == "date"


def test_mapping_command_is_idempotent(es):
    call_command("create_elastic_mapping", stdout=StringIO())


def test_save_update_delete_roundtrip(es):
    article = Article.objects.create(title="  Hello  ", desc="Body", active=True)
    docs = _docs(es, f"{PREFIX}articles")
    assert docs[article.pk]["title"] == "Hello"
    assert docs[article.pk]["desc"] == "Body"
    assert "timestamp" in docs[article.pk]

    article.active = False
    article.save()
    assert article.pk not in _docs(es, f"{PREFIX}articles")

    article.active = True
    article.save()
    article.delete()
    assert _docs(es, f"{PREFIX}articles") == {}


def test_rollback_leaves_index_untouched(es):
    with pytest.raises(RuntimeError), transaction.atomic():
        Article.objects.create(title="ghost", active=True)
        raise RuntimeError
    assert _docs(es, f"{PREFIX}articles") == {}


def test_bulk_reindex(es):
    with mock.patch.object(ArticleIndex._meta, "_client", mock.MagicMock()):
        shown = Article.objects.create(title="a", active=True)
        hidden = Article.objects.create(title="b", active=False)  # never indexed
    out = StringIO()
    call_command("create_elastic_index", "testapp.article", stdout=out)
    assert "1 indexed, 1 removed" in out.getvalue()
    assert set(_docs(es, f"{PREFIX}articles")) == {shown.pk}
    assert hidden.pk


def test_mapping_conflict_suggests_delete(es):
    with mock.patch.object(ArticleIndex, "mapping", ArticleIndex.mapping._clone()):
        ArticleIndex.mapping.field("created", Keyword())
        with pytest.raises(CommandError, match="--delete"):
            call_command("create_elastic_mapping", stdout=StringIO())
    call_command("create_elastic_mapping", "--delete", stdout=StringIO())


def test_indexed_manager_update_and_bulk_create(es):
    stories = Story.objects.bulk_create([Story(title="a"), Story(title="b")])
    assert set(_docs(es, f"{PREFIX}stories")) == {s.pk for s in stories}

    Story.objects.filter(pk=stories[0].pk).update(published=False)
    assert set(_docs(es, f"{PREFIX}stories")) == {stories[1].pk}

    Story.objects.update(title="renamed")
    assert {d["title"] for d in _docs(es, f"{PREFIX}stories").values()} == {"renamed"}


def test_every_auto_mapped_type_round_trips(es):
    class TypedIndex(ModelIndex):
        class Meta:
            model = Typed
            client = es
            index = f"{PREFIX}typed"

    try:
        TypedIndex.init()
        row = Typed.objects.create(
            flag=True,
            small=7,
            big=2**40,
            ratio=0.5,
            price=Decimal("12.34"),
            day=datetime.date(2026, 1, 2),
            uid=uuid.UUID("12345678-1234-5678-1234-567812345678"),
            ip="2001:db8::1",
            email="a@example.com",
        )
        doc = _docs(es, f"{PREFIX}typed")[row.pk]
        assert doc["flag"] is True
        assert doc["big"] == 2**40
        assert doc["price"] == 12.34
        assert doc["day"] == "2026-01-02"
        assert doc["uid"] == "12345678-1234-5678-1234-567812345678"
        assert doc["ip"] == "2001:db8::1"
        mapping = es.indices.get_mapping(index=f"{PREFIX}typed")[f"{PREFIX}typed"]
        props = mapping["mappings"]["properties"]
        assert props["uid"]["type"] == "keyword"
        assert props["price"]["type"] == "double"
    finally:
        ModelIndex.registry.pop(Typed, None)


def test_search_view_against_real_hits(es):
    for i in range(5):
        Article.objects.create(title=f"New York {i}", desc="city", active=True)
    Article.objects.create(title="Boston", desc="city", active=True)
    es.indices.refresh(index=f"{PREFIX}articles")

    class S(SearchView):
        indexer = ArticleIndex
        filter_fields = ["title"]
        paginate_by = 2

    response = S.as_view()(RequestFactory().get("/", {"q": "city"}))
    response.render()
    assert response.context_data["paginator"].count == 6
    assert len(list(response.context_data["hits"])) == 2

    # title uses the keyword analyzer: the whole value is one token
    response = S.as_view()(RequestFactory().get("/", {"title": "Boston"}))
    response.render()
    assert [h.title for h in response.context_data["hits"]] == ["Boston"]
    assert b"page=2" not in response.content


def test_reindex_removes_orphaned_documents(es):
    kept = Article.objects.create(title="kept", active=True)
    # A document whose row was deleted while Elasticsearch was down
    es.index(index=f"{PREFIX}articles", id="999999", document={"title": "orphan"})
    out = StringIO()
    call_command("create_elastic_index", "testapp.article", stdout=out)
    assert "1 orphaned" in out.getvalue()
    assert set(_docs(es, f"{PREFIX}articles")) == {kept.pk}


def test_bad_filter_values_on_typed_fields(es):
    Story.objects.create(title="a", published=True)
    es.indices.refresh(index=f"{PREFIX}stories")

    class S(SearchView):
        indexer = StoryIndex
        filter_fields = ["published", "id"]

    for params, expected in [
        ({"published": "maybe"}, 0),
        ({"id": "abc"}, 0),
        ({"published": "true"}, 1),
    ]:
        response = S.as_view()(RequestFactory().get("/", params))
        response.render()
        assert response.context_data["paginator"].count == expected, params
