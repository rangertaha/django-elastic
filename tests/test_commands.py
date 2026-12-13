"""Tests for the management commands (Elasticsearch fully mocked)."""

from io import StringIO
from unittest import mock

import pytest
from django.core.management import CommandError, call_command
from elasticsearch.dsl import Mapping

from tests.testapp.models import Article

pytestmark = pytest.mark.django_db


class TestCreateElasticIndex:
    def test_indexes_registered_models(self, es_client, bulk):
        visible = Article.objects.create(title="Visible", active=True)
        hidden = Article.objects.create(title="Hidden", active=False)

        out = StringIO()
        call_command("create_elastic_index", stdout=out)

        assert "Indexing: 2 - Article" in out.getvalue()
        assert "1 indexed, 1 removed" in out.getvalue()
        # The indexable instance is indexed, the other removed, in one
        # bulk stream through the indexer's client
        assert [(a["_op_type"], a["_id"]) for a in bulk.actions] == [
            ("index", visible.pk),
            ("delete", hidden.pk),
        ]
        assert bulk.actions[0]["_index"] == "test-articles"
        assert bulk.actions[0]["_source"]["title"] == "Visible"
        assert bulk.calls[0]["client"] is es_client
        es_client.index.assert_not_called()

    def test_no_instances_is_a_clean_run(self, bulk):
        out = StringIO()
        call_command("create_elastic_index", stdout=out)

        assert "Indexing: 0 - Article" in out.getvalue()
        assert bulk.actions == []

    def test_batch_size(self, bulk):
        Article.objects.create(title="x")
        call_command("create_elastic_index", "--batch-size", "50", stdout=StringIO())
        assert bulk.calls[0]["chunk_size"] == 50

    def test_deleting_a_missing_document_is_not_an_error(self, bulk):
        hidden = Article.objects.create(title="Hidden", active=False)
        bulk.status[hidden.pk] = 404
        out = StringIO()
        call_command("create_elastic_index", stdout=out)
        assert "0 indexed, 1 removed" in out.getvalue()

    def test_failed_documents_are_reported(self, bulk):
        bad = Article.objects.create(title="x", active=True)
        bulk.status[bad.pk] = 400
        err = StringIO()
        with pytest.raises(CommandError, match="1 document"):
            call_command("create_elastic_index", stdout=StringIO(), stderr=err)
        assert "400" in err.getvalue()

    def test_limit_to_named_models(self, bulk):
        Article.objects.create(title="x")
        out = StringIO()
        call_command("create_elastic_index", "testapp.article", stdout=out)
        assert "Indexing: 1 - Article" in out.getvalue()
        assert len(bulk.actions) == 1

    def test_unknown_model_is_an_error(self, bulk):
        Article.objects.create(title="x")
        with pytest.raises(CommandError, match="testapp.plain"):
            call_command(
                "create_elastic_index",
                "testapp.article",
                "testapp.plain",
                stdout=StringIO(),
            )
        # Nothing is indexed when a label is wrong
        assert bulk.actions == []


class TestCreateElasticMapping:
    def test_creates_mapping_for_each_indexer(self, es_client):
        with mock.patch.object(Mapping, "save") as save:
            call_command("create_elastic_mapping", stdout=StringIO())

        assert sorted(c.args[0] for c in save.call_args_list) == [
            "test-articles",
            "test-stories",
        ]
        assert all(c.kwargs["using"] is es_client for c in save.call_args_list)
        es_client.indices.delete.assert_not_called()

    def test_delete_drops_index_first(self, es_client):
        with mock.patch.object(Mapping, "save"):
            call_command("create_elastic_mapping", "--delete", stdout=StringIO())

        es_client.indices.delete.assert_has_calls(
            [
                mock.call(index="test-articles", ignore_unavailable=True),
                mock.call(index="test-stories", ignore_unavailable=True),
            ],
            any_order=True,
        )
