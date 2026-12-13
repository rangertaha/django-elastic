"""Tests for delastic.indexer with a mocked Elasticsearch client."""

from datetime import datetime
from unittest import mock

import pytest
from django.db import models
from elasticsearch import NotFoundError
from elasticsearch.dsl import (
    Boolean,
    Date,
    Double,
    Keyword,
    Long,
    Mapping,
    Search,
    Text,
    UnsignedLong,
)

from delastic import indexer as indexer_module
from delastic.indexer import BaseModelIndex, ModelIndex, default_client, default_index
from delastic.signals import (
    mapping_post_delete,
    mapping_post_index,
    mapping_pre_delete,
    mapping_pre_index,
    post_delete,
    post_index,
    pre_delete,
    pre_index,
)
from tests.testapp.indexers import ArticleIndex
from tests.testapp.models import Article, Plain


class TestRegistry:
    def test_model_registered(self):
        assert ModelIndex.registry[Article] is ArticleIndex

    def test_doc_type_defaults_to_snake_case_class_name(self):
        assert ArticleIndex._meta.doc_type == "article_index"
        assert isinstance(ArticleIndex.mapping, Mapping)

    def test_indexer_for_model(self):
        assert ModelIndex.indexer_for_model(Article) is ArticleIndex
        assert ModelIndex.indexer_for_model(Plain) is None

    def test_indexer_for_instance(self):
        instance = Article(title="hello")
        indexer = ModelIndex.indexer_for_instance(instance)
        assert isinstance(indexer, ArticleIndex)
        assert indexer.instance is instance

    def test_indexer_for_instance_unregistered_model(self):
        assert ModelIndex.indexer_for_instance(Plain(name="x")) is None

    def test_meta_options(self):
        meta = ArticleIndex._meta
        assert meta.model is Article
        assert meta.index == "test-articles"
        assert meta.fields == ["title", "desc", "created"]
        assert meta.exclude == ["url"]


class TestMapping:
    def test_mapping_built_from_model_fields(self):
        fields = ArticleIndex.fields
        assert fields["title"]["type"] == "text"
        assert fields["desc"]["type"] == "text"
        assert fields["created"]["type"] == "date"

    def test_meta_fields_and_exclude_limit_the_mapping(self):
        # Meta.fields = title/desc/created, Meta.exclude = url
        fields = ArticleIndex.fields
        assert set(fields) == {"title", "desc", "created"}

    def test_all_model_fields_mapped_without_meta_fields(self):
        del ModelIndex.registry[Article]

        class AllFieldsIndex(ModelIndex):
            class Meta:
                model = Article
                client = mock.MagicMock()
                doc_type = "all_fields_index"

        try:
            fields = AllFieldsIndex.fields
            assert fields["id"]["type"] == "long"  # BigAutoField
            assert fields["url"]["type"] == "text"  # URLField is a CharField
            assert fields["views"]["type"] == "long"
            assert fields["active"]["type"] == "boolean"
        finally:
            ModelIndex.registry[Article] = ArticleIndex

    def test_indexer_only_field_is_added(self):
        del ModelIndex.registry[Article]

        class ExtraIndex(ModelIndex):
            summary = Text()

            class Meta:
                model = Article
                client = mock.MagicMock()
                fields = ["title"]
                doc_type = "extra_index"

            def clean_summary(self):
                return self.instance.title[:3]

        try:
            assert set(ExtraIndex.fields) == {"title", "summary"}
            assert ExtraIndex(Article(title="abcdef")).record["summary"] == "abc"
        finally:
            ModelIndex.registry[Article] = ArticleIndex

    def test_indexer_field_overrides_model_mapping(self):
        # ArticleIndex declares title = Text(analyzer="keyword").
        assert ArticleIndex.fields["title"]["analyzer"] == "keyword"

    def test_translate_field(self):
        name, dsl = ArticleIndex._translate_field(Article._meta.get_field("title"))
        assert (name, dsl) == ("title", Text)

        name, dsl = ArticleIndex._translate_field(Article._meta.get_field("created"))
        assert (name, dsl) == ("created", Date)

    @pytest.mark.parametrize(
        ("field", "dsl"),
        [
            (models.BooleanField(name="f"), Boolean),
            (models.IntegerField(name="f"), Long),
            (models.PositiveIntegerField(name="f"), Long),
            (models.SmallIntegerField(name="f"), Long),
            (models.PositiveBigIntegerField(name="f"), UnsignedLong),
            (models.FloatField(name="f"), Double),
            (models.BigIntegerField(name="f"), Long),
            (models.BigAutoField(name="f"), Long),
            (models.DecimalField(name="f"), Double),
            (models.UUIDField(name="f"), Keyword),
            (models.SlugField(name="f"), Text),
            (models.EmailField(name="f"), Text),
            (models.DateField(name="f"), Date),
        ],
    )
    def test_translate_field_types(self, field, dsl):
        field.concrete = True
        assert ArticleIndex._translate_field(field) == ("f", dsl)

    def test_untranslatable_fields(self):
        assert ArticleIndex._translate_field(models.BinaryField(name="b")) == (
            None,
            None,
        )
        fk = models.ForeignKey(Article, on_delete=models.CASCADE, name="fk")
        fk.concrete = True
        assert ArticleIndex._translate_field(fk) == (None, None)

    def test_init_saves_mapping_and_sends_signals(self, es_client):
        pre, post = mock.Mock(), mock.Mock()
        mapping_pre_index.connect(pre)
        mapping_post_index.connect(post)
        try:
            with mock.patch.object(Mapping, "save") as save:
                ArticleIndex.init()
        finally:
            mapping_pre_index.disconnect(pre)
            mapping_post_index.disconnect(post)
        save.assert_called_once_with("test-articles", using=es_client)
        assert pre.call_args.kwargs["sender"] is ArticleIndex
        assert post.call_args.kwargs["mapping"] is ArticleIndex.mapping

    def test_drop_deletes_index_and_sends_signals(self, es_client):
        pre, post = mock.Mock(), mock.Mock()
        mapping_pre_delete.connect(pre)
        mapping_post_delete.connect(post)
        try:
            ArticleIndex.drop()
        finally:
            mapping_pre_delete.disconnect(pre)
            mapping_post_delete.disconnect(post)
        es_client.indices.delete.assert_called_once_with(
            index="test-articles", ignore_unavailable=True
        )
        assert pre.call_args.kwargs["index"] == "test-articles"
        post.assert_called_once()


class TestDocumentCleaning:
    def test_clean_uses_clean_methods_and_instance_attrs(self):
        instance = Article(title="  Hello  ", desc="Body")
        indexer = ArticleIndex(instance)
        # clean_title() strips whitespace; desc/created come straight from
        # the instance.
        assert indexer.record["title"] == "Hello"
        assert indexer.record["desc"] == "Body"
        assert indexer.record["created"] is None

    def test_no_instance_no_record(self):
        indexer = ArticleIndex()
        assert indexer.record == {}
        assert indexer.instance is None

    def test_timestamp_is_timezone_aware(self):
        ts = ArticleIndex(Article(title="x")).timestamp()
        assert isinstance(ts, datetime)
        assert ts.tzinfo is not None


@pytest.mark.django_db
class TestSaveDelete:
    def test_save_indexes_document(self, es_client):
        article = Article.objects.create(title=" Title ", desc="Body")
        es_client.reset_mock()

        indexer = ArticleIndex(article)
        indexer.save()

        es_client.index.assert_called_once()
        kwargs = es_client.index.call_args.kwargs
        assert kwargs["index"] == "test-articles"
        assert kwargs["id"] == article.pk
        document = kwargs["document"]
        assert document["title"] == "Title"
        assert document["desc"] == "Body"
        assert document["timestamp"].tzinfo is not None

    def test_save_sends_signals(self, es_client):
        article = Article.objects.create(title="x")
        seen = []

        def on_pre(sender, **kwargs):
            seen.append("pre")

        def on_post(sender, **kwargs):
            seen.append("post")

        pre_index.connect(on_pre)
        post_index.connect(on_post)
        try:
            ArticleIndex(article).save()
        finally:
            pre_index.disconnect(on_pre)
            post_index.disconnect(on_post)
        assert seen == ["pre", "post"]

    def test_delete_removes_document(self, es_client):
        article = Article.objects.create(title="x")
        es_client.reset_mock()

        ArticleIndex(article).delete()

        es_client.delete.assert_called_once()
        kwargs = es_client.delete.call_args.kwargs
        assert kwargs["index"] == "test-articles"
        assert kwargs["id"] == article.pk

    def test_delete_ignores_missing_document(self, es_client):
        article = Article.objects.create(title="x")
        es_client.delete.side_effect = NotFoundError(
            "not found", mock.Mock(status=404), {}
        )
        seen = []

        def on_pre(sender, **kwargs):
            seen.append("pre")

        def on_post(sender, **kwargs):
            seen.append("post")

        pre_delete.connect(on_pre)
        post_delete.connect(on_post)
        try:
            # Must not raise, and must still emit both signals.
            ArticleIndex(article).delete()
        finally:
            pre_delete.disconnect(on_pre)
            post_delete.disconnect(on_post)
        assert seen == ["pre", "post"]

    def test_delete_raises_other_client_errors(self, es_client):
        article = Article.objects.create(title="x")
        es_client.delete.side_effect = ConnectionError("cluster down")
        with pytest.raises(ConnectionError):
            ArticleIndex(article).delete()

    def test_clean_id_is_pk(self, es_client):
        article = Article.objects.create(title="x")
        assert ArticleIndex(article).clean_id() == article.pk

    def test_indexable_defaults_to_true(self):
        assert BaseModelIndex.indexable(mock.Mock()) is True

    def test_update_indexes_or_deletes(self, es_client):
        article = Article.objects.create(title="x", active=True)
        es_client.reset_mock()
        ArticleIndex(article).update()
        es_client.index.assert_called_once()

        article.active = False
        es_client.reset_mock()
        ArticleIndex(article).update()
        es_client.delete.assert_called_once()
        es_client.index.assert_not_called()


class TestSearch:
    def test_search_uses_meta_client_and_index(self, es_client):
        search = ArticleIndex.search()
        assert isinstance(search, Search)
        assert search._index == ["test-articles"]
        assert search._using is es_client

    def test_search_accepts_overrides(self):
        other = mock.MagicMock(name="other-client")
        search = ArticleIndex.search(es=other, index="other-index")
        assert search._index == ["other-index"]
        assert search._using is other


def test_default_client_uses_configured_hosts():
    default_client.cache_clear()
    try:
        with mock.patch.object(indexer_module, "Elasticsearch") as es_cls:
            assert default_client() is default_client()
        es_cls.assert_called_once_with(hosts=["http://localhost:9200"])
    finally:
        default_client.cache_clear()


def test_default_index_is_per_model():
    assert default_index(Article) == "test-index-testapp-article"

    class NoIndexSet(ModelIndex):
        class Meta:
            model = Plain
            client = mock.MagicMock()

    try:
        assert NoIndexSet._meta.index == "test-index-testapp-plain"
    finally:
        del ModelIndex.registry[Plain]
