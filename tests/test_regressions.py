"""Regression tests for bugs found in the bug hunt."""

from io import StringIO
from unittest import mock

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import CommandError, call_command
from django.db import transaction
from django.http import Http404
from django.test import RequestFactory, override_settings

from delastic import settings as delastic_settings
from delastic.indexer import ModelIndex
from delastic.views import SearchView
from tests.testapp.indexers import MOCK_ES, ArticleIndex
from tests.testapp.models import Article, FeaturedArticle, Note, ProxyArticle


def _cleanup(*keys):
    for key in keys:
        ModelIndex.registry.pop(key, None)
    ModelIndex.registry[Article] = ArticleIndex


def test_same_class_name_in_two_modules_gets_its_own_mapping():
    # An indexer named like an existing one (e.g. ArticleIndex in another
    # app) must not reuse the other indexer's mapping.
    ns = {"ModelIndex": ModelIndex, "Note": Note, "client": mock.MagicMock()}
    exec(
        "class ArticleIndex(ModelIndex):\n"
        "    class Meta:\n"
        "        model = Note\n"
        "        client = client\n",
        ns,
    )
    try:
        assert set(ns["ArticleIndex"].fields) == {"id", "text"}
        assert set(ArticleIndex.fields) == {"title", "desc", "created"}
    finally:
        _cleanup(Note)


def test_subclassed_indexer_keeps_parent_meta():
    class CustomArticleIndex(ArticleIndex):
        def clean_title(self):
            return "custom"

    try:
        assert CustomArticleIndex._meta.model is Article
        assert CustomArticleIndex._meta.index == "test-articles"
        assert set(CustomArticleIndex.fields) == {"title", "desc", "created"}
        assert ModelIndex.registry[Article] is CustomArticleIndex
    finally:
        _cleanup()


@pytest.mark.django_db
def test_proxy_model_instances_are_indexed(
    es_client, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        ProxyArticle.objects.create(title="via proxy", active=True)
    es_client.index.assert_called_once()
    assert es_client.index.call_args.kwargs["index"] == "test-articles"


@pytest.mark.django_db(transaction=True)
def test_rolled_back_save_is_not_indexed(es_client):
    with pytest.raises(RuntimeError), transaction.atomic():
        Article.objects.create(title="ghost", active=True)
        raise RuntimeError("rollback")
    es_client.index.assert_not_called()


@pytest.mark.django_db(transaction=True)
def test_delete_after_commit_uses_the_old_pk(es_client):
    article = Article.objects.create(title="x", active=True)
    pk = article.pk
    es_client.reset_mock()
    with transaction.atomic():
        article.delete()
        es_client.delete.assert_not_called()  # waits for the commit
    assert es_client.delete.call_args.kwargs["id"] == pk


@pytest.mark.django_db
def test_create_index_uses_default_manager(bulk):
    class NoteIndex(ModelIndex):
        class Meta:
            model = Note
            client = MOCK_ES
            index = "notes"

    try:
        Note.items.create(text="hello")
        call_command("create_elastic_index", "testapp.note", stdout=StringIO())
    finally:
        _cleanup(Note)


def test_hosts_given_as_a_string():
    with override_settings(DJANGO_ELASTIC={"hosts": "es1"}):
        assert delastic_settings.elastic_hosts() == ["http://es1:9200"]


def test_client_options_passed_to_default_client():
    from delastic import indexer as indexer_module

    opts = {"api_key": "k", "request_timeout": 5}
    indexer_module.default_client.cache_clear()
    try:
        with (
            override_settings(DJANGO_ELASTIC={"options": opts}),
            mock.patch.object(indexer_module, "Elasticsearch") as es_cls,
        ):
            indexer_module.default_client()
        es_cls.assert_called_once_with(
            hosts=["http://localhost:9200"], api_key="k", request_timeout=5
        )
    finally:
        indexer_module.default_client.cache_clear()


def test_page_links_keep_filters(es_client):
    class S(SearchView):
        indexer = ArticleIndex
        filter_fields = ["category"]
        paginate_by = 1

    es_client.count.return_value = {"count": 3}
    es_client.search.return_value = mock.Mock(
        body={"hits": {"total": {"value": 3}, "hits": []}}
    )
    request = RequestFactory().get("/", {"q": "x", "category": "tech"})
    response = S.as_view()(request)
    response.render()
    assert b"category=tech" in response.content


def test_second_indexer_for_a_model_is_rejected():
    with pytest.raises(ImproperlyConfigured, match="testapp.Article already has"):

        class AnotherArticleIndex(ModelIndex):
            class Meta:
                model = Article
                client = MOCK_ES

    assert ModelIndex.registry[Article] is ArticleIndex


def test_override_settings_reaches_indexers_without_meta():
    class NoteIndex(ModelIndex):
        class Meta:
            model = Note

    from delastic import indexer as indexer_module

    try:
        with (
            override_settings(DJANGO_ELASTIC={"index": "other"}),
            mock.patch.object(indexer_module, "Elasticsearch") as es_cls,
        ):
            assert NoteIndex._meta.index == "other-testapp-note"
            assert NoteIndex._meta.es is es_cls.return_value
        assert NoteIndex._meta.index == "test-index-testapp-note"
    finally:
        indexer_module.default_client.cache_clear()
        _cleanup(Note)


@pytest.mark.django_db
def test_bulk_update_sends_signals(bulk):
    from delastic.signals import post_delete, post_index, pre_delete, pre_index

    shown = Article.objects.create(title="a", active=True)
    hidden = Article.objects.create(title="b", active=False)
    seen = []

    def recorder(name):
        def handler(sender, instance, **kwargs):
            seen.append((name, instance.pk))

        return handler

    handlers = {
        pre_index: recorder("pre_index"),
        post_index: recorder("post_index"),
        pre_delete: recorder("pre_delete"),
        post_delete: recorder("post_delete"),
    }
    for sig, handler in handlers.items():
        sig.connect(handler)
    try:
        assert ArticleIndex.bulk_update([shown, hidden]) == (1, 1, [])
    finally:
        for sig, handler in handlers.items():
            sig.disconnect(handler)
    assert sorted(seen) == sorted(
        [
            ("pre_index", shown.pk),
            ("post_index", shown.pk),
            ("pre_delete", hidden.pk),
            ("post_delete", hidden.pk),
        ]
    )


def test_paging_stops_at_max_result_window(es_client):
    class S(SearchView):
        indexer = ArticleIndex
        paginate_by = 10

    es_client.count.return_value = {"count": 50_000}
    es_client.search.return_value = mock.Mock(
        body={"hits": {"total": {"value": 50_000}, "hits": []}}
    )
    ok = S.as_view()(RequestFactory().get("/", {"page": "1000"}))
    assert ok.context_data["paginator"].num_pages == 1000

    with pytest.raises(Http404):
        S.as_view()(RequestFactory().get("/", {"page": "1001"}))

    class Raised(S):
        max_results = 20_000

    ok = Raised.as_view()(RequestFactory().get("/", {"page": "2000"}))
    assert ok.context_data["paginator"].count == 20_000


# --- second bug hunt ---------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_elasticsearch_failure_does_not_break_the_commit(es_client, caplog):
    # An outage must not raise out of the commit, nor stop the app's own
    # on_commit callbacks queued after ours.
    es_client.index.side_effect = ConnectionError("cluster down")
    ran = []
    with transaction.atomic():
        Article.objects.create(title="x", active=True)
        transaction.on_commit(lambda: ran.append("app callback"))
    assert ran == ["app callback"]
    assert "cluster down" in caplog.text


@pytest.mark.parametrize(
    ("hosts", "expected"),
    [
        (["es1:9201"], ["http://es1:9201"]),
        (["[::1]:9201"], ["http://[::1]:9201"]),
        (
            [{"host": "es1", "port": 9201, "scheme": "https"}],
            [{"host": "es1", "port": 9201, "scheme": "https"}],
        ),
    ],
)
def test_host_forms(hosts, expected):
    with override_settings(DJANGO_ELASTIC={"hosts": hosts}):
        assert delastic_settings.elastic_hosts() == expected


def test_options_none_is_no_options():
    with override_settings(DJANGO_ELASTIC={"options": None}):
        assert delastic_settings.get_settings()["options"] == {}


def test_index_prefix_is_lowercased_without_a_model():
    from delastic.indexer import default_index

    with override_settings(DJANGO_ELASTIC={"index": "MySite"}):
        assert default_index() == "mysite"


def test_filter_on_text_field_matches_instead_of_term(es_client):
    class S(SearchView):
        indexer = ArticleIndex
        filter_fields = ["title", "category"]

    es_client.count.return_value = {"count": 0}
    es_client.search.return_value = mock.Mock(
        body={"hits": {"total": {"value": 0}, "hits": []}}
    )
    request = RequestFactory().get("/", {"title": "New York", "category": "tech"})
    S.as_view()(request).render()
    filters = es_client.search.call_args.kwargs["body"]["query"]["bool"]["filter"]
    # title is a text field: a term query would never match "New York"
    assert {"match": {"title": {"query": "New York", "operator": "and"}}} in filters
    # category isn't in the mapping: exact term
    assert {"term": {"category": "tech"}} in filters


def test_create_mapping_conflict_is_a_command_error(es_client):
    from elasticsearch import BadRequestError
    from elasticsearch.dsl import Mapping

    error = BadRequestError("illegal_argument_exception", mock.Mock(status=400), {})
    with mock.patch.object(Mapping, "save", side_effect=error):
        with pytest.raises(CommandError, match="--delete"):
            call_command("create_elastic_mapping", stdout=StringIO())


def test_model_timestamp_field_is_not_overwritten():
    indexer = ArticleIndex()
    indexer.record = {"timestamp": "model value"}
    assert indexer.document()["timestamp"] == "model value"


# --- third round ---------------------------------------------------------------


@pytest.fixture
def proxy_index():
    class ProxyArticleIndex(ModelIndex):
        class Meta:
            model = ProxyArticle
            client = MOCK_ES
            index = "test-proxy-articles"
            fields = ["title"]

    yield ProxyArticleIndex
    _cleanup(ProxyArticle)


@pytest.mark.django_db
def test_saving_concrete_model_updates_proxy_indexes_too(
    es_client, proxy_index, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        article = Article.objects.create(title="x", active=True)
    assert sorted(c.kwargs["index"] for c in es_client.index.call_args_list) == [
        "test-articles",
        "test-proxy-articles",
    ]

    es_client.reset_mock()
    with django_capture_on_commit_callbacks(execute=True):
        article.delete()
    assert sorted(c.kwargs["index"] for c in es_client.delete.call_args_list) == [
        "test-articles",
        "test-proxy-articles",
    ]


def test_proxy_sharing_its_concrete_models_index_is_an_error(proxy_index):
    from delastic.checks import check_shared_indexes

    with mock.patch.object(proxy_index._meta, "_index", "test-articles"):
        assert [e.id for e in check_shared_indexes()] == ["delastic.E001"]


@pytest.mark.django_db
def test_deferred_fields_load_in_one_query(es_client, django_assert_num_queries):
    Article.objects.create(title="t", desc="d", active=True)
    article = Article.objects.only("pk").get()
    with django_assert_num_queries(1):
        record = ArticleIndex(article).record
    assert (record["title"], record["desc"]) == ("t", "d")


@pytest.mark.django_db
def test_delete_does_not_build_the_document(
    es_client, django_capture_on_commit_callbacks
):
    article = Article.objects.create(title="x", active=True)
    with (
        mock.patch.object(ArticleIndex, "clean_title", side_effect=AssertionError),
        django_capture_on_commit_callbacks(execute=True),
    ):
        article.delete()
    es_client.delete.assert_called_once()


# --- fourth round (independent review) -----------------------------------------


@pytest.mark.django_db
def test_index_reflects_the_saved_row_not_the_instance(
    es_client, django_capture_on_commit_callbacks
):
    article = Article.objects.create(title="old", desc="", active=True)
    article.title = "unsaved edit"
    article.desc = "d"
    with django_capture_on_commit_callbacks(execute=True):
        article.save(update_fields=["desc"])
    document = es_client.index.call_args.kwargs["document"]
    assert (document["title"], document["desc"]) == ("old", "d")


@pytest.mark.django_db
def test_f_expression_saves_index_the_stored_value(
    es_client, django_capture_on_commit_callbacks
):
    class ViewsIndex(ModelIndex):
        class Meta:
            model = Note
            client = es_client
            index = "notes"

    try:
        note = Note.items.create(text="a")
        from django.db.models import Value
        from django.db.models.functions import Concat

        note.text = Concat("text", Value("b"))
        with django_capture_on_commit_callbacks(execute=True):
            note.save()
        assert es_client.index.call_args.kwargs["document"]["text"] == "ab"
    finally:
        _cleanup(Note)


@pytest.mark.django_db
def test_reindex_prunes_documents_of_deleted_rows(es_client, bulk):
    kept = Article.objects.create(title="kept", active=True)
    es_client.reset_mock()
    # The index still holds docs for rows deleted while Elasticsearch was down
    with mock.patch(
        "delastic.indexer.scan",
        return_value=iter([{"_id": str(kept.pk)}, {"_id": "9998"}, {"_id": "9999"}]),
    ):
        out = StringIO()
        call_command("create_elastic_index", stdout=out)
    deletes = sorted(a["_id"] for a in bulk.actions if a["_op_type"] == "delete")
    assert deletes == ["9998", "9999"]
    assert "2 orphaned" in out.getvalue()


@pytest.mark.django_db
def test_saving_mti_child_updates_parent_index(
    es_client, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        child = FeaturedArticle.objects.create(title="child", active=True)
    es_client.index.assert_called_once()
    kwargs = es_client.index.call_args.kwargs
    assert (kwargs["index"], kwargs["id"]) == ("test-articles", child.pk)


def test_indexers_modules_are_autodiscovered():
    from django.apps import apps

    with mock.patch("delastic.apps.autodiscover_modules") as discover:
        apps.get_app_config("delastic").ready()
    discover.assert_called_once_with("indexers")


@pytest.mark.parametrize(
    ("field", "value"),
    [("views", "abc"), ("active", "maybe"), ("created", "yesterday")],
)
def test_bad_filter_value_matches_nothing(es_client, field, value):
    class S(SearchView):
        indexer = ArticleIndex
        filter_fields = ["views", "active", "created"]

    with mock.patch.dict(
        ArticleIndex.fields,
        {"views": {"type": "integer"}, "active": {"type": "boolean"}},
    ):
        view = S()
        view.setup(RequestFactory().get("/", {field: value}))
        body = view.get_queryset().to_dict()
    assert body["query"]["bool"]["filter"] == [{"match_none": {}}]


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [("views", "12", 12), ("active", "true", True), ("active", "0", False)],
)
def test_good_filter_values_are_converted(es_client, field, value, expected):
    class S(SearchView):
        indexer = ArticleIndex
        filter_fields = ["views", "active"]

    with mock.patch.dict(
        ArticleIndex.fields,
        {"views": {"type": "integer"}, "active": {"type": "boolean"}},
    ):
        view = S()
        view.setup(RequestFactory().get("/", {field: value}))
        body = view.get_queryset().to_dict()
    assert body["query"]["bool"]["filter"] == [{"term": {field: expected}}]


def test_default_template_handles_a_field_named_items(es_client):
    es_client.count.return_value = {"count": 1}
    es_client.search.return_value = mock.Mock(
        body={
            "hits": {
                "total": {"value": 1},
                "hits": [{"_index": "i", "_id": "1", "_source": {"items": ["a", "b"]}}],
            }
        }
    )

    class S(SearchView):
        indexer = ArticleIndex

    response = S.as_view()(RequestFactory().get("/"))
    response.render()
    assert b"items" in response.content


def test_declaring_a_timestamp_field_keeps_saves_working():
    from elasticsearch.dsl import Date

    class StampedIndex(ArticleIndex):
        timestamp = Date()

    try:
        document = StampedIndex(Article(pk=1, title="x")).document()
        assert document["timestamp"] is not None
        assert StampedIndex.fields["timestamp"]["type"] == "date"
    finally:
        _cleanup()


@pytest.mark.parametrize(
    ("hosts", "expected"),
    [
        ([{"host": "es1"}], [{"host": "es1", "port": 9200, "scheme": "http"}]),
        (["::1"], ["http://[::1]:9200"]),
    ],
)
def test_more_host_forms(hosts, expected):
    with override_settings(DJANGO_ELASTIC={"hosts": hosts}):
        assert delastic_settings.elastic_hosts() == expected


def test_broken_connection_settings_are_a_check_error_not_a_crash():
    from delastic import indexer as indexer_module
    from delastic.checks import check_shared_indexes

    class NoClient(ModelIndex):
        class Meta:
            model = Note

    try:
        indexer_module.default_client.cache_clear()
        with override_settings(DJANGO_ELASTIC={"hosts": ["http://["]}):
            errors = check_shared_indexes()
        assert [e.id for e in errors] == ["delastic.E002"]
    finally:
        indexer_module.default_client.cache_clear()
        _cleanup(Note)


@pytest.mark.django_db
def test_prune_skipped_for_custom_document_ids(bulk):
    class CustomIdIndex(ArticleIndex):
        def clean_id(self):
            return f"article-{self.instance.pk}"

    try:
        Article.objects.create(title="x", active=True)
        err = StringIO()
        call_command("create_elastic_index", stdout=StringIO(), stderr=err)
        assert "Not pruning" in err.getvalue()
    finally:
        _cleanup()


@pytest.mark.django_db
def test_rows_hidden_by_the_default_manager_are_removed(es_client, bulk):
    from django.db import models

    class Visible(models.Manager):
        def get_queryset(self):
            return super().get_queryset().filter(active=True)

    article = Article.objects.create(title="x", active=True)
    Article.objects.filter(pk=article.pk).update(active=False)  # "soft delete"
    with mock.patch.object(Article._meta, "default_manager", Visible()) as manager:
        manager.model = Article
        ArticleIndex.sync_rows([article.pk])
    assert [(a["_op_type"], a["_id"]) for a in bulk.actions] == [("delete", article.pk)]
