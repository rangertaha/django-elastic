"""Tests for the management commands (Elasticsearch fully mocked)."""

from io import StringIO
from unittest import mock

import pytest
from django.core.management import call_command
from elasticsearch.dsl import Mapping

from tests.testapp.models import Article, Typed

pytestmark = pytest.mark.django_db


class TestCreateElasticIndex:
    def test_indexes_registered_models(self, es_client):
        indexed = Article.objects.create(title="Visible", active=True)
        Article.objects.create(title="Hidden", active=False)
        es_client.reset_mock()

        out = StringIO()
        call_command("create_elastic_index", stdout=out)

        assert "Indexing: 2 - Article" in out.getvalue()
        # One indexable instance is indexed, the non-indexable one is
        # deleted from the index.
        es_client.index.assert_called_once()
        assert es_client.index.call_args.kwargs["id"] == indexed.pk
        es_client.delete.assert_called_once()

    def test_model_without_objects_manager(self, es_client):
        typed = Typed.items.create(name="x")
        es_client.reset_mock()

        out = StringIO()
        call_command("create_elastic_index", stdout=out)

        assert "Indexing: 1 - Typed" in out.getvalue()
        assert es_client.index.call_args.kwargs["id"] == typed.pk

    def test_no_instances_is_a_clean_run(self, es_client):
        es_client.reset_mock()
        out = StringIO()
        call_command("create_elastic_index", stdout=out)

        assert "Indexing: 0 - Article" in out.getvalue()
        es_client.index.assert_not_called()
        es_client.delete.assert_not_called()


class TestCreateElasticMapping:
    def test_saves_mapping_for_each_indexer(self, es_client):
        with mock.patch.object(Mapping, "save") as save:
            out = StringIO()
            call_command("create_elastic_mapping", stdout=out)

        assert "ArticleIndex -> index test-articles" in out.getvalue()
        assert "TypedIndex -> index test-typed" in out.getvalue()
        save.assert_any_call("test-articles", using=es_client)
        save.assert_any_call("test-typed", using=es_client)
