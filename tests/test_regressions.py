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
from tests.testapp.models import Article, FeaturedArticle, Note, ProxyArticle, Story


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
    assert {
        "match": {"title": {"query": "New York", "operator": "and", "lenient": True}}
    } in filters
    # category isn't in the mapping: the exact value
    assert {"match": {"category": {"query": "tech", "lenient": True}}} in filters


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
    ("field", "value", "expected"),
    [
        ("views", "abc", "abc"),
        ("views", "12", "12"),
        ("active", "maybe", "maybe"),
        ("active", "Yes", True),
        ("active", "0", False),
        ("created", "yesterday", "yesterday"),
    ],
)
def test_filters_are_lenient_matches(es_client, field, value, expected):
    # Elasticsearch parses the value: one the field can't hold matches
    # nothing instead of failing the search (checked live in
    # test_integration.py)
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
    assert body["query"]["bool"]["filter"] == [
        {"match": {field: {"query": expected, "lenient": True}}}
    ]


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


# --- fifth round -----------------------------------------------------------------


def test_init_survives_a_parallel_create(es_client):
    from elasticsearch import BadRequestError
    from elasticsearch.dsl import Mapping

    raced = BadRequestError(
        "resource_already_exists_exception",
        mock.Mock(status=400),
        {"error": {"type": "resource_already_exists_exception"}},
    )
    with mock.patch.object(Mapping, "save", side_effect=[raced, None]) as save:
        ArticleIndex.init()
    assert save.call_count == 2


def test_init_reraises_other_errors(es_client):
    from elasticsearch import BadRequestError
    from elasticsearch.dsl import Mapping

    conflict = BadRequestError(
        "illegal_argument_exception",
        mock.Mock(status=400),
        {"error": {"type": "illegal_argument_exception"}},
    )
    with (
        mock.patch.object(Mapping, "save", side_effect=conflict),
        pytest.raises(BadRequestError),
    ):
        ArticleIndex.init()


# --- fifth round: second independent review --------------------------------------


@pytest.mark.django_db
def test_sync_rows_accepts_string_pks(bulk):
    a = Article.objects.create(title="a", active=True)
    b = Article.objects.create(title="b", active=True)
    assert ArticleIndex.sync_rows([str(a.pk), str(b.pk)]) == (2, 0, [])
    assert {act["_op_type"] for act in bulk.actions} == {"index"}


@pytest.mark.django_db
def test_clone_in_one_transaction_indexes_both_rows(
    es_client, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        article = Article.objects.create(title="original", active=True)
        article.pk = None
        article.title = "copy"
        article.save()
    indexed = sorted(
        (c.kwargs["id"], c.kwargs["document"]["title"])
        for c in es_client.index.call_args_list
    )
    assert [title for _, title in indexed] == ["original", "copy"]


@pytest.mark.django_db
def test_bulk_errors_from_indexed_queryset_are_logged(
    bulk, caplog, django_capture_on_commit_callbacks
):
    story = Story.objects.create(title="a")
    bulk.status[story.pk] = 400
    with django_capture_on_commit_callbacks(execute=True):
        Story.objects.filter(pk=story.pk).update(title="b")
    assert "rejected 1 document" in caplog.text


def test_custom_clean_id_does_not_overwrite_the_id_field():
    class NoteIndex(ModelIndex):
        class Meta:
            model = Note
            client = MOCK_ES

        def clean_id(self):
            return f"note-{self.instance.pk}"

    try:
        indexer = NoteIndex(Note(pk=7, text="x"))
        assert indexer.doc_id == "note-7"
        assert indexer.record["id"] == 7
    finally:
        _cleanup(Note)


@pytest.mark.django_db
def test_saving_mti_parent_updates_child_index(
    es_client, django_capture_on_commit_callbacks
):
    class FeaturedIndex(ModelIndex):
        class Meta:
            model = FeaturedArticle
            client = es_client
            index = "test-featured"
            fields = ["title", "badge"]

    try:
        child = FeaturedArticle.objects.create(title="old", active=True)
        parent = Article.objects.get(pk=child.pk)
        parent.title = "new"
        es_client.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            parent.save()
        featured = [
            c.kwargs
            for c in es_client.index.call_args_list
            if c.kwargs["index"] == "test-featured"
        ]
        assert [k["document"]["title"] for k in featured] == ["new"]
    finally:
        _cleanup(FeaturedArticle)


@pytest.mark.django_db
def test_bulk_create_without_pks_warns(
    bulk, caplog, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        Story.objects.bulk_create([Story(title="a")], ignore_conflicts=True)
    assert "create_elastic_index" in caplog.text


@pytest.mark.django_db
def test_update_reindexes_rows_that_match_only_by_the_update(
    bulk, django_capture_on_commit_callbacks
):
    from delastic.managers import IndexedQuerySet

    first = Story.objects.create(title="a", published=True)
    real_read = IndexedQuerySet._read_pks
    late = []

    def read_then_insert(qs):
        pks = real_read(qs)
        if not late:
            # Another request adds a matching row before the update runs
            late.append(Story.objects.create(title="late", published=True))
        return pks

    with (
        mock.patch.object(IndexedQuerySet, "_read_pks", read_then_insert),
        django_capture_on_commit_callbacks(execute=True),
    ):
        rows = Story.objects.filter(published=True).update(title="x")
    # Django's update: both rows changed, and both reindexed
    assert rows == 2
    assert Story.objects.get(pk=late[0].pk).title == "x"
    indexed = {a["_id"]: a["_source"]["title"] for a in bulk.actions}
    assert indexed == {first.pk: "x", late[0].pk: "x"}


# --- sixth round: third independent review ---------------------------------------

from tests.testapp.models import Coded, SoftDeleted, Stamped  # noqa: E402


@pytest.mark.django_db(databases=["default", "other"])
def test_update_honours_using(bulk, django_capture_on_commit_callbacks):
    Story.objects.using("default").create(pk=1, title="default row")
    Story.objects.using("other").create(pk=1, title="other row")
    with django_capture_on_commit_callbacks(execute=True, using="other"):
        Story.objects.using("other").update(title="changed")
    assert Story.objects.using("default").get(pk=1).title == "default row"
    assert Story.objects.using("other").get(pk=1).title == "changed"
    assert bulk.actions[-1]["_source"]["title"] == "changed"


@pytest.mark.django_db(databases=["default", "other"])
def test_bulk_update_honours_using(bulk, django_capture_on_commit_callbacks):
    Story.objects.using("default").create(pk=1, title="default row")
    row = Story.objects.using("other").create(pk=1, title="other row")
    row.title = "changed"
    with django_capture_on_commit_callbacks(execute=True, using="other"):
        Story.objects.using("other").bulk_update([row], ["title"])
    assert Story.objects.using("default").get(pk=1).title == "default row"
    assert Story.objects.using("other").get(pk=1).title == "changed"


@pytest.mark.django_db
def test_child_only_clean_id_does_not_break_parent_deletes(
    es_client, django_capture_on_commit_callbacks
):
    class FeaturedIndex(ModelIndex):
        class Meta:
            model = FeaturedArticle
            client = es_client
            index = "test-featured"

        def clean_id(self):
            return f"{self.instance.badge}-{self.instance.pk}"

    try:
        child = FeaturedArticle.objects.create(title="t", badge="gold", active=True)
        with django_capture_on_commit_callbacks(execute=True):
            Article.objects.get(pk=child.pk).delete()
        assert not Article.objects.filter(pk=child.pk).exists()
        deleted = {
            (c.kwargs["index"], c.kwargs["id"]) for c in es_client.delete.call_args_list
        }
        assert ("test-featured", f"gold-{child.pk}") in deleted
        assert ("test-articles", child.pk) in deleted
    finally:
        _cleanup(FeaturedArticle)


@pytest.mark.django_db
def test_changing_a_pk_with_update_reindexes(bulk, django_capture_on_commit_callbacks):
    class CodedIndex(ModelIndex):
        class Meta:
            model = Coded
            client = MOCK_ES
            index = "coded"

    try:
        Coded.objects.create(code="old", name="n")
        with django_capture_on_commit_callbacks(execute=True):
            Coded.objects.filter(code="old").update(code="new")
        ops = sorted((a["_op_type"], a["_id"]) for a in bulk.actions)
        assert ops == [("delete", "old"), ("index", "new")]
    finally:
        _cleanup(Coded)


@pytest.mark.django_db
def test_soft_delete_with_filtering_base_manager(
    es_client, bulk, django_capture_on_commit_callbacks
):
    class SoftIndex(ModelIndex):
        class Meta:
            model = SoftDeleted
            client = es_client
            index = "soft"

    try:
        row = SoftDeleted.objects.create(title="x")
        es_client.reset_mock()
        row.deleted = True
        with django_capture_on_commit_callbacks(execute=True):
            row.save()
        es_client.delete.assert_called_once()

        with django_capture_on_commit_callbacks(execute=True):
            restored = SoftDeleted.all_objects.filter(deleted=True).update(
                deleted=False
            )
        assert restored == 1
        assert ("index", row.pk) in [(a["_op_type"], a["_id"]) for a in bulk.actions]
    finally:
        _cleanup(SoftDeleted)


def test_ordering_string_and_get_ordering(es_client):
    class ByString(SearchView):
        indexer = ArticleIndex
        ordering = "-created"

    class ByMethod(SearchView):
        indexer = ArticleIndex

        def get_ordering(self):
            return ["title.raw"]

    for view_cls, expected in [
        (ByString, [{"created": {"order": "desc"}}]),
        (ByMethod, ["title.raw"]),
    ]:
        view = view_cls()
        view.setup(RequestFactory().get("/"))
        assert view.get_queryset().to_dict()["sort"] == expected


def test_null_non_date_timestamp_field_is_left_alone():
    class StampedIndex(ModelIndex):
        class Meta:
            model = Stamped
            client = MOCK_ES

    try:
        assert (
            StampedIndex(Stamped(pk=1, timestamp=None)).document()["timestamp"] is None
        )
        assert StampedIndex(Stamped(pk=1, timestamp=5)).document()["timestamp"] == 5
    finally:
        _cleanup(Stamped)


@pytest.mark.django_db
def test_model_names_match_case_insensitively(bulk):
    with mock.patch.object(Article._meta, "app_label", "TestApp"):
        out, err = StringIO(), StringIO()
        call_command("create_elastic_index", "TestApp.Article", stdout=out, stderr=err)
    assert "Indexing:" in out.getvalue()
    assert err.getvalue() == ""


# --- seventh round: fourth independent review -------------------------------------


@pytest.mark.django_db
def test_update_keeps_the_querysets_filter(bulk, django_capture_on_commit_callbacks):
    from django.db import models

    from delastic.managers import IndexedQuerySet

    claimed = Story.objects.create(title="a", published=False)
    taken = Story.objects.create(title="b", published=False)
    real_read = IndexedQuerySet._read_pks

    def read_then_take(qs):
        pks = real_read(qs)
        # Another worker claims a row between the read and the update
        models.QuerySet(Story).filter(pk=taken.pk).update(published=True)
        return pks

    with (
        mock.patch.object(IndexedQuerySet, "_read_pks", read_then_take),
        django_capture_on_commit_callbacks(execute=True),
    ):
        rows = Story.objects.filter(published=False).update(title="claimed")
    assert rows == 1
    assert Story.objects.get(pk=claimed.pk).title == "claimed"
    assert Story.objects.get(pk=taken.pk).title == "b"


@pytest.mark.django_db
def test_update_can_use_annotations(bulk, django_capture_on_commit_callbacks):
    from django.db.models import F
    from django.db.models.functions import Upper

    row = Story.objects.create(title="abc", published=True)
    with django_capture_on_commit_callbacks(execute=True):
        Story.objects.annotate(upper=Upper("title")).update(title=F("upper"))
    assert Story.objects.get(pk=row.pk).title == "ABC"
    assert bulk.actions[-1]["_source"]["title"] == "ABC"


@pytest.mark.django_db
def test_update_refuses_slices_and_unions():
    from django.db import NotSupportedError

    Story.objects.create(title="a")
    with pytest.raises(TypeError):
        Story.objects.all()[:1].update(title="x")
    with pytest.raises(NotSupportedError):
        Story.objects.filter(pk=1).union(Story.objects.all()).update(title="x")
    assert Story.objects.get().title == "a"


@pytest.mark.django_db
def test_update_without_indexers_is_one_query(django_assert_num_queries):
    Coded.objects.bulk_create([Coded(code=str(i), name="n") for i in range(1500)])
    with django_assert_num_queries(1):
        assert Coded.objects.update(name="m") == 1500


@pytest.mark.django_db
def test_one_failing_clean_id_does_not_skip_the_other_deletes(
    es_client, caplog, django_capture_on_commit_callbacks
):
    class BrokenProxyIndex(ModelIndex):
        class Meta:
            model = ProxyArticle
            client = es_client
            index = "test-broken-proxy"

        def clean_id(self):
            raise RuntimeError("boom")

    try:
        row = Article.objects.create(title="t", active=True)
        pk = row.pk
        with django_capture_on_commit_callbacks(execute=True):
            row.delete()
        deleted = [
            (c.kwargs["index"], c.kwargs["id"]) for c in es_client.delete.call_args_list
        ]
        assert deleted == [("test-articles", pk)]
        assert "BrokenProxyIndex" in caplog.text
    finally:
        _cleanup(ProxyArticle)


@pytest.mark.django_db
def test_pk_change_with_custom_clean_id_warns(
    bulk, caplog, django_capture_on_commit_callbacks
):
    class CodedIndex(ModelIndex):
        class Meta:
            model = Coded
            client = MOCK_ES
            index = "coded"

        def clean_id(self):
            return f"coded-{self.instance.pk}"

    try:
        Coded.objects.create(code="old", name="n")
        with django_capture_on_commit_callbacks(execute=True):
            Coded.objects.filter(code="old").update(code="new")
        assert [(a["_op_type"], a["_id"]) for a in bulk.actions] == [
            ("index", "coded-new")
        ]
        assert "overrides clean_id" in caplog.text
    finally:
        _cleanup(Coded)


@pytest.mark.django_db
def test_id_field_without_a_model_id_is_the_document_id():
    from elasticsearch.dsl import Keyword

    class CodedIndex(ModelIndex):
        id = Keyword()

        class Meta:
            model = Coded
            client = MOCK_ES
            index = "coded"

    try:
        row = Coded.objects.create(code="k1", name="n")
        assert CodedIndex(row).record["id"] == "k1"
    finally:
        _cleanup(Coded)


@pytest.mark.django_db
def test_unmapped_timestamp_field_still_gets_an_indexing_time():
    import datetime

    class StampedIndex(ModelIndex):
        class Meta:
            model = Stamped
            client = MOCK_ES
            index = "stamped"
            exclude = ["timestamp"]

    try:
        row = Stamped.objects.create(timestamp=5)
        stamp = StampedIndex(row).document()["timestamp"]
        assert isinstance(stamp, datetime.datetime)
    finally:
        _cleanup(Stamped)


# --- eighth round: fifth independent review ---------------------------------------

from tests.testapp.models import Pair, Plain  # noqa: E402


@pytest.mark.django_db
def test_keep_parents_delete_keeps_the_parents_documents(
    es_client, django_capture_on_commit_callbacks
):
    class FeaturedIndex(ModelIndex):
        class Meta:
            model = FeaturedArticle
            client = es_client
            index = "test-featured"

    try:
        child = FeaturedArticle.objects.create(title="t", badge="gold", active=True)
        pk = child.pk
        with django_capture_on_commit_callbacks(execute=True):
            child.delete(keep_parents=True)
        assert Article.objects.filter(pk=pk).exists()
        deleted = [c.kwargs["index"] for c in es_client.delete.call_args_list]
        assert deleted == ["test-featured"]

        # Without keep_parents both rows go, and both documents with them
        other = FeaturedArticle.objects.create(title="u", badge="gold", active=True)
        es_client.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            other.delete()
        deleted = sorted(c.kwargs["index"] for c in es_client.delete.call_args_list)
        assert deleted == ["test-articles", "test-featured"]
    finally:
        _cleanup(FeaturedArticle)


@pytest.mark.django_db
def test_composite_pk_document_ids(bulk, django_capture_on_commit_callbacks):
    class PairIndex(ModelIndex):
        class Meta:
            model = Pair
            client = MOCK_ES
            index = "pairs"

    try:
        Pair.objects.create(a=1, b="x,y", name="n")
        Pair.objects.create(a=1, b="z", name="n")
        with django_capture_on_commit_callbacks(execute=True):
            Pair.objects.filter(a=1).update(name="m")
        ids = sorted(a["_id"] for a in bulk.actions)
        assert ids == ['[1, "x,y"]', '[1, "z"]']

        # prune reads them back: only the document of a missing row goes
        hits = [{"_id": i} for i in [*ids, '[2, "gone"]', "not json"]]
        bulk.actions.clear()
        with mock.patch("delastic.indexer.scan", return_value=iter(hits)):
            removed, errors = PairIndex.prune()
        assert (removed, errors) == (2, [])
        assert sorted(a["_id"] for a in bulk.actions) == ['[2, "gone"]', "not json"]
    finally:
        _cleanup(Pair)


@pytest.mark.django_db
def test_update_clears_the_result_cache(bulk):
    qs = Story.objects.all()
    Story.objects.create(title="old")
    assert [s.title for s in qs] == ["old"]
    qs.update(title="new")
    assert [s.title for s in qs] == ["new"]


@pytest.mark.django_db
def test_update_with_no_rows_still_checks_its_arguments():
    from django.core.exceptions import FieldDoesNotExist

    with pytest.raises(FieldDoesNotExist):
        Story.objects.filter(title="nothing").update(nosuch=1)


def test_meta_of_an_indexer_can_be_subclassed():
    class Base(ModelIndex):
        class Meta:
            model = Plain
            client = MOCK_ES
            index = "base"

    try:

        class Renamed(Base):
            class Meta(Base.Meta):
                index = "renamed"

        assert (Renamed._meta.index, Renamed._meta.model) == ("renamed", Plain)
    finally:
        _cleanup(Plain)


@pytest.mark.parametrize(
    ("conf", "expected"),
    [
        ({"hosts": ["http://es1"]}, "http://es1:9200"),
        ({"hosts": ["http://es1"], "port": 9201}, "http://es1:9201"),
        ({"hosts": ["https://es1"]}, "https://es1"),
        ({"hosts": ["https://es1"], "port": 9201}, "https://es1:9201"),
        ({"hosts": ["http://u:p@es1/base"]}, "http://u:p@es1:9200/base"),
        ({"hosts": ["http://[::1]"]}, "http://[::1]:9200"),
        ({"hosts": ["es1:9201/"]}, "http://es1:9201"),
        ({"hosts": ["u:p@es1:9201"]}, "http://u:p@es1:9201"),
        ({"hosts": ["u:p@es1"]}, "http://u:p@es1:9200"),
        ({"hosts": ["u:p@es1"], "scheme": "https"}, "https://u:p@es1:9200"),
    ],
)
def test_url_hosts_without_a_port(conf, expected):
    from delastic.settings import elastic_hosts

    with override_settings(DJANGO_ELASTIC=conf):
        assert elastic_hosts() == [expected]


# --- ninth round: sixth independent review ----------------------------------------

from tests.testapp.models import Priced, Profile  # noqa: E402


def test_unpaginated_search_view_fetches_more_than_ten(es_client):
    class S(SearchView):
        indexer = ArticleIndex
        paginate_by = None

    es_client.search.return_value = mock.Mock(
        body={"hits": {"total": {"value": 0}, "hits": []}}
    )
    S.as_view()(RequestFactory().get("/")).render()
    assert es_client.search.call_args.kwargs["body"]["size"] == S.max_results


def test_cloud_id_in_options():
    from delastic.indexer import default_client

    conf = {"options": {"cloud_id": "x:" + "YQ==", "api_key": "k"}}
    with (
        override_settings(DJANGO_ELASTIC=conf),
        mock.patch("delastic.indexer.Elasticsearch") as client,
    ):
        default_client()
    client.assert_called_once_with(cloud_id="x:YQ==", api_key="k")


def test_float_fields_are_doubles():
    from tests.testapp.models import Typed

    class TypedIndex(ModelIndex):
        class Meta:
            model = Typed
            client = MOCK_ES

    try:
        assert TypedIndex.fields["ratio"] == {"type": "double"}
    finally:
        _cleanup(Typed)


@pytest.mark.django_db
def test_decimal_pk_has_one_document_id(bulk, django_capture_on_commit_callbacks):
    from decimal import Decimal

    class PricedIndex(ModelIndex):
        class Meta:
            model = Priced
            client = MOCK_ES
            index = "priced"

    try:
        MOCK_ES.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            row = Priced.objects.create(code=Decimal("1.50"), name="a")
        with django_capture_on_commit_callbacks(execute=True):
            Priced.objects.filter(pk=row.pk).update(name="b")
        assert MOCK_ES.index.call_args.kwargs["id"] == "1.5"
        assert [a["_id"] for a in bulk.actions] == ["1.5"]
        # A delete through an instance built with another spelling
        with django_capture_on_commit_callbacks(execute=True):
            Priced(code=Decimal("1.500")).delete()
        assert MOCK_ES.delete.call_args.kwargs["id"] == "1.5"
    finally:
        _cleanup(Priced)


@pytest.mark.django_db
def test_update_moving_a_one_to_one_pk_to_an_instance(
    bulk, django_capture_on_commit_callbacks
):
    class ProfileIndex(ModelIndex):
        class Meta:
            model = Profile
            client = MOCK_ES
            index = "profiles"

    try:
        first, second = Plain.objects.create(), Plain.objects.create()
        Profile.objects.create(owner=first, bio="x")
        with django_capture_on_commit_callbacks(execute=True):
            Profile.objects.filter(pk=first.pk).update(owner=second)
        ops = sorted((a["_op_type"], a["_id"]) for a in bulk.actions)
        assert ops == [("delete", first.pk), ("index", second.pk)]
    finally:
        _cleanup(Profile)


@pytest.mark.parametrize("size", ["0", "-3", "x"])
def test_batch_size_must_be_positive(size):
    with pytest.raises(CommandError, match="batch_size|batch-size"):
        call_command("create_elastic_index", "--batch-size", size, stdout=StringIO())


# --- tenth round: seventh independent review --------------------------------------

from tests.testapp.models import Book, Leaflet, Shelf  # noqa: E402


@pytest.mark.django_db
def test_uuid_pk_deleted_through_a_hex_string(
    es_client, django_capture_on_commit_callbacks
):
    import uuid

    from tests.testapp.models import Token

    class TokenIndex(ModelIndex):
        class Meta:
            model = Token
            client = es_client
            index = "tokens"

    try:
        key = uuid.uuid4()
        Token.objects.create(key=key)
        with django_capture_on_commit_callbacks(execute=True):
            Token(key=key.hex).delete()
        assert es_client.delete.call_args.kwargs["id"] == str(key)
    finally:
        _cleanup(Token)


@pytest.mark.django_db
def test_reverse_foreign_key_add_is_reindexed(bulk, django_capture_on_commit_callbacks):
    from elasticsearch.dsl import Integer

    class BookIndex(ModelIndex):
        shelf_id = Integer()

        class Meta:
            model = Book
            client = MOCK_ES
            index = "books"

    try:
        shelf = Shelf.objects.create()
        book = Book.objects.create(title="b")
        with django_capture_on_commit_callbacks(execute=True):
            shelf.book_set.add(book)
        assert bulk.actions[-1]["_source"]["shelf_id"] == shelf.pk
    finally:
        _cleanup(Book)


def test_plain_base_manager_with_foreign_key_warns():
    from delastic.checks import check_base_managers

    class LeafletIndex(ModelIndex):
        class Meta:
            model = Leaflet
            client = MOCK_ES
            index = "leaflets"

    class BookIndex(ModelIndex):
        class Meta:
            model = Book
            client = MOCK_ES
            index = "books"

    try:
        warnings = check_base_managers()
        assert [(w.id, w.obj) for w in warnings] == [("delastic.W001", Leaflet)]
    finally:
        _cleanup(Leaflet, Book)


def test_index_signals_are_sent_by_the_indexer_class(es_client):
    from delastic.signals import post_index

    received = []

    def handler(sender, instance, indexer, **kwargs):
        received.append((sender, indexer))

    post_index.connect(handler, sender=ArticleIndex)
    try:
        indexer = ArticleIndex(Article(pk=1, title="t"))
        indexer.save()
    finally:
        post_index.disconnect(handler, sender=ArticleIndex)
    assert received == [(ArticleIndex, indexer)]


def test_missing_index_is_created_with_its_mapping_before_a_write(es_client):
    from delastic import indexer as indexer_module

    indexer_module._known_indexes.clear()
    es_client.indices.exists.return_value = False
    with mock.patch.object(ArticleIndex, "init") as init:
        ArticleIndex(Article(pk=1, title="t")).save()
        ArticleIndex(Article(pk=2, title="u")).save()
    init.assert_called_once_with()  # checked once per process
    indexer_module._known_indexes.clear()


@pytest.mark.django_db
def test_empty_string_pk_is_reported_not_indexed(bulk, caplog):
    class CodedIndex(ModelIndex):
        class Meta:
            model = Coded
            client = MOCK_ES
            index = "coded"

    try:
        row = Coded.objects.create(code="", name="n")
        MOCK_ES.reset_mock()
        CodedIndex(row).save()
        MOCK_ES.index.assert_not_called()
        assert "empty document id" in caplog.text
        _, _, errors = CodedIndex.bulk_update([row])
        assert bulk.actions == [] and len(errors) == 1
    finally:
        _cleanup(Coded)


def test_meta_fields_all():
    class AllIndex(ModelIndex):
        class Meta:
            model = Plain
            client = MOCK_ES
            fields = "__all__"

    try:
        assert set(AllIndex.fields) >= {"id", "name"}
    finally:
        _cleanup(Plain)


# --- eleventh round: eighth independent review ------------------------------------


@pytest.mark.django_db
def test_composite_pk_parts_are_normalised(
    bulk, es_client, django_capture_on_commit_callbacks
):
    class PairIndex(ModelIndex):
        class Meta:
            model = Pair
            client = es_client
            index = "pairs"

    try:
        row = Pair.objects.create(a="3", b="z", name="n")
        indexed, deleted, _ = PairIndex.sync_rows([("3", "z")])
        assert (indexed, deleted) == (1, 0)
        assert [a["_id"] for a in bulk.actions] == ['[3, "z"]']
        with django_capture_on_commit_callbacks(execute=True):
            row.delete()
        assert es_client.delete.call_args.kwargs["id"] == '[3, "z"]'
    finally:
        _cleanup(Pair)


@override_settings(USE_TZ=True, TIME_ZONE="Europe/Paris")
def test_datetime_pk_ids_are_utc():
    import datetime

    from delastic.indexer import doc_id_for

    utc = datetime.datetime(2024, 1, 1, 10, tzinfo=datetime.UTC)
    paris = datetime.datetime(
        2024, 1, 1, 12, tzinfo=datetime.timezone(datetime.timedelta(hours=2))
    )
    naive = datetime.datetime(2024, 1, 1, 11)  # Paris is UTC+1 in January
    assert doc_id_for(utc) == doc_id_for(paris) == doc_id_for(naive) == str(utc)


def test_search_view_without_an_index_lists_nothing(es_client):
    from elasticsearch import NotFoundError

    error = NotFoundError(
        "index_not_found_exception",
        mock.Mock(status=404),
        {"error": {"type": "index_not_found_exception"}},
    )
    es_client.count.side_effect = error
    es_client.search.side_effect = error

    class S(SearchView):
        indexer = ArticleIndex

    response = S.as_view()(RequestFactory().get("/", {"q": "x"}))
    response.render()
    assert response.status_code == 200
    assert response.context_data["paginator"].count == 0

    class Unpaginated(S):
        paginate_by = None

    response = Unpaginated.as_view()(RequestFactory().get("/"))
    response.render()
    assert list(response.context_data["hits"]) == []


# --- twelfth round: ninth independent review --------------------------------------


@pytest.mark.django_db
def test_update_changing_part_of_a_composite_pk(
    bulk, django_capture_on_commit_callbacks
):
    class PairIndex(ModelIndex):
        class Meta:
            model = Pair
            client = MOCK_ES
            index = "pairs"

    try:
        Pair.objects.create(a=1, b="x y", name="n")
        with django_capture_on_commit_callbacks(execute=True):
            Pair.objects.filter(a=1).update(a=2)
        ops = sorted((a["_op_type"], a["_id"]) for a in bulk.actions)
        assert ops == [("delete", '[1, "x y"]'), ("index", '[2, "x y"]')]
    finally:
        _cleanup(Pair)


@override_settings(USE_TZ=True, TIME_ZONE="America/Chicago")
def test_naive_datetime_pk_uses_the_default_time_zone():
    import datetime

    from django.utils import timezone

    from delastic.indexer import doc_id_for

    naive = datetime.datetime(2024, 1, 1, 12)
    with timezone.override("America/New_York"):
        assert doc_id_for(naive) == "2024-01-01 18:00:00+00:00"


@pytest.mark.django_db
def test_sync_row_takes_a_composite_document_id(bulk, es_client):
    class PairIndex(ModelIndex):
        class Meta:
            model = Pair
            client = es_client
            index = "pairs"

    try:
        Pair.objects.create(a=1, b="x", name="n")
        PairIndex.sync_row('[1, "x"]')
        assert es_client.index.call_args.kwargs["id"] == '[1, "x"]'
    finally:
        _cleanup(Pair)


@pytest.mark.parametrize(
    ("conf", "expected"),
    [
        ({"hosts": ["es1"], "port": None}, "http://es1:9200"),
        ({"hosts": ["es1/prefix"]}, "http://es1:9200/prefix"),
        ({"hosts": ["es1:9201/prefix/"]}, "http://es1:9201/prefix"),
        ({"hosts": [" es1 "]}, "http://es1:9200"),
    ],
)
def test_host_paths_and_null_port(conf, expected):
    from delastic.settings import elastic_hosts

    with override_settings(DJANGO_ELASTIC=conf):
        assert elastic_hosts() == [expected]


def test_w001_ignores_hidden_reverse_relations():
    from django.db import models

    from delastic.checks import check_base_managers
    from delastic.managers import IndexedManager

    class Hidden(models.Model):
        shelf = models.ForeignKey(Shelf, on_delete=models.CASCADE, related_name="+")
        objects = IndexedManager()

        class Meta:
            app_label = "testapp"

    class HiddenIndex(ModelIndex):
        class Meta:
            model = Hidden
            client = MOCK_ES
            index = "hidden"

    try:
        assert check_base_managers() == []
    finally:
        _cleanup(Hidden)


# --- thirteenth round: tenth independent review -----------------------------------


@pytest.mark.django_db
@pytest.mark.filterwarnings("ignore:DateTimeField .* received a naive datetime")
def test_bulk_create_with_naive_datetime_pks_is_indexed(bulk):
    import datetime

    from tests.testapp.models import Event

    class EventIndex(ModelIndex):
        class Meta:
            model = Event
            client = MOCK_ES
            index = "events"

    try:
        with override_settings(USE_TZ=True):
            Event.objects.create(at=datetime.datetime(2024, 1, 1, 12), name="a")
            bulk.actions.clear()
            indexed, deleted, _ = EventIndex.sync_rows(["2024-01-01 12:00"])
        assert (indexed, deleted) == (1, 0)
        assert [a["_op_type"] for a in bulk.actions] == ["index"]
    finally:
        _cleanup(Event)


def test_paginator_counts_post_filtered_hits(es_client):
    from delastic.views import SearchPaginator

    es_client.search.return_value = mock.Mock(
        body={"hits": {"total": {"value": 5, "relation": "eq"}, "hits": []}}
    )
    search = ArticleIndex.search().post_filter("term", active=True)
    assert SearchPaginator(search, 10).count == 5
    es_client.count.assert_not_called()
    body = es_client.search.call_args.kwargs["body"]
    assert body["size"] == 0 and body["track_total_hits"] is True


@pytest.mark.django_db(databases=["default", "other"])
def test_sync_and_prune_read_the_write_database(bulk):
    Story.objects.using("other").create(pk=7, title="only on other")
    with mock.patch("delastic.indexer.router.db_for_write", return_value="other"):
        from tests.testapp.indexers import StoryIndex

        indexed, _, _ = StoryIndex.sync_rows([7])
    assert indexed == 1


# --- fourteenth round: eleventh independent review --------------------------------


@pytest.mark.django_db
def test_update_across_a_to_many_relation_updates_each_row_once(bulk):
    from django.db import connection
    from django.db.models import F, Value
    from django.db.models.functions import Concat

    from tests.testapp.models import Part

    stories = [Story.objects.create(title=f"s{i}") for i in range(5)]
    for _ in range(2):  # interleaved, so each story's repeats are apart
        for story in stories:
            Part.objects.create(story=story)
    # Small statements, so a repeated pk would fall into two of them
    with mock.patch.object(
        type(connection.features),
        "max_query_params",
        new_callable=mock.PropertyMock,
        return_value=4,
    ):
        rows = (
            Story.objects.filter(part__id__gt=0)
            .order_by("part__id")
            .update(title=Concat(F("title"), Value("!")))
        )
    assert rows == 5
    assert sorted(Story.objects.values_list("title", flat=True)) == [
        f"s{i}!" for i in range(5)
    ]


@pytest.mark.django_db
def test_prune_removes_other_spellings_of_live_ids(bulk):
    from decimal import Decimal

    class PricedIndex(ModelIndex):
        class Meta:
            model = Priced
            client = MOCK_ES
            index = "priced"

    try:
        Priced.objects.create(code=Decimal("1.50"))
        hits = [{"_id": "1.5"}, {"_id": "1.50"}]
        with mock.patch("delastic.indexer.scan", return_value=iter(hits)):
            removed, _ = PricedIndex.prune()
        assert removed == 1
        assert [a["_id"] for a in bulk.actions] == ["1.50"]
    finally:
        _cleanup(Priced)


def test_unsaved_instances_have_no_document_id(bulk):
    from tests.testapp.indexers import StoryIndex

    assert StoryIndex(Story(title="x")).doc_id is None
    _, _, errors = ArticleIndex.bulk_update([Article(title="a"), Article(title="b")])
    assert bulk.actions == [] and len(errors) == 2


# --- fifteenth round: twelfth independent review ----------------------------------


@pytest.mark.django_db
def test_bulk_update_within_the_databases_parameter_limit(
    bulk, django_capture_on_commit_callbacks
):
    from django.db import connection

    stories = [Story.objects.create(title="a") for _ in range(100)]
    for story in stories:
        story.title = "b"
    with (
        mock.patch.object(
            type(connection.features),
            "max_query_params",
            new_callable=mock.PropertyMock,
            return_value=200,
        ),
        django_capture_on_commit_callbacks(execute=True),
    ):
        Story.objects.bulk_update(stories, ["title"])
    assert set(Story.objects.values_list("title", flat=True)) == {"b"}
    assert len({a["_id"] for a in bulk.actions}) == 100


# --- sixteenth round: thirteenth independent review -------------------------------

from tests.testapp.models import Both, Right  # noqa: E402


@pytest.mark.django_db
def test_second_multi_table_parent_is_indexed_under_its_own_pk(
    bulk, es_client, django_capture_on_commit_callbacks
):
    class RightIndex(ModelIndex):
        class Meta:
            model = Right
            client = es_client
            index = "rights"

    class BothIndex(ModelIndex):
        class Meta:
            model = Both
            client = es_client
            index = "boths"

    try:
        with django_capture_on_commit_callbacks(execute=True):
            lonely = Right.objects.create(y="lonely")
        es_client.reset_mock()
        with django_capture_on_commit_callbacks(execute=True):
            both = Both.objects.create(x="a", y="b")
        indexed = {
            (c.kwargs["index"], c.kwargs["id"]): c.kwargs["document"]
            for c in es_client.index.call_args_list
        }
        assert both.right_id != lonely.pk
        assert indexed[("rights", both.right_id)]["y"] == "b"
        assert ("rights", lonely.pk) not in indexed

        # Saving the parent row updates the child's document
        es_client.reset_mock()
        right = Right.objects.get(pk=both.right_id)
        right.y = "c"
        with django_capture_on_commit_callbacks(execute=True):
            right.save()
        indexed = {
            (c.kwargs["index"], c.kwargs["id"]): c.kwargs["document"]
            for c in es_client.index.call_args_list
        }
        assert indexed[("boths", both.pk)]["y"] == "c"
    finally:
        _cleanup(Right, Both)


@pytest.mark.django_db(databases=["default", "other"])
def test_create_elastic_index_reads_the_write_database(bulk):
    Story.objects.using("default").create(pk=1, title="NEW")
    Story.objects.using("other").create(pk=1, title="OLD")
    with mock.patch(
        "delastic.management.commands.create_elastic_index.router.db_for_write",
        return_value="default",
    ):
        call_command("create_elastic_index", "testapp.story", stdout=StringIO())
    assert [a["_source"]["title"] for a in bulk.actions] == ["NEW"]
    bulk.actions.clear()
    call_command(
        "create_elastic_index",
        "testapp.story",
        "--database",
        "other",
        "--no-prune",
        stdout=StringIO(),
    )
    assert [a["_source"]["title"] for a in bulk.actions] == ["OLD"]


@pytest.mark.django_db
def test_removals_by_id_send_delete_signals(bulk):
    from delastic.signals import post_delete, pre_delete

    received = []

    def handler(signal, sender, instance, indexer, doc_id, **kwargs):
        assert indexer.doc_id == doc_id
        received.append((signal, sender, instance, doc_id))

    pre_delete.connect(handler, sender=ArticleIndex)
    post_delete.connect(handler, sender=ArticleIndex)
    try:
        ArticleIndex._delete_ids([41])
    finally:
        pre_delete.disconnect(handler, sender=ArticleIndex)
        post_delete.disconnect(handler, sender=ArticleIndex)
    assert received == [
        (pre_delete, ArticleIndex, None, 41),
        (post_delete, ArticleIndex, None, 41),
    ]


@pytest.mark.django_db
def test_one_failing_row_does_not_stop_a_bulk_run(bulk):
    good = Article.objects.create(title="good", active=True)
    bad = Article.objects.create(title="bad", active=True)
    original = ArticleIndex.document

    def document(self):
        if self.instance.pk == bad.pk:
            raise RuntimeError("broken clean_ method")
        return original(self)

    with mock.patch.object(ArticleIndex, "document", document):
        indexed, _, errors = ArticleIndex.bulk_update([bad, good])
    assert indexed == 1 and len(errors) == 1
    assert [a["_id"] for a in bulk.actions] == [good.pk]
