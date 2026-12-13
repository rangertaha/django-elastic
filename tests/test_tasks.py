"""Tests for the post_save/post_delete receivers in delastic.tasks.

The receivers defer to ``transaction.on_commit``; the tests run inside a
transaction, so they run the captured callbacks explicitly.
"""

import pytest

from tests.testapp.models import Article, Plain

pytestmark = pytest.mark.django_db


def test_saving_indexable_instance_indexes_it(
    es_client, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        article = Article.objects.create(title="Fresh", active=True)

    es_client.index.assert_called_once()
    assert es_client.index.call_args.kwargs["id"] == article.pk
    es_client.delete.assert_not_called()


def test_saving_non_indexable_instance_deletes_it(
    es_client, django_capture_on_commit_callbacks
):
    # ArticleIndex.indexable() returns False when active is False, so a
    # save must remove any stale document instead of indexing it.
    with django_capture_on_commit_callbacks(execute=True):
        Article.objects.create(title="Hidden", active=False)

    es_client.index.assert_not_called()
    es_client.delete.assert_called_once()


def test_deleting_instance_removes_document(
    es_client, django_capture_on_commit_callbacks
):
    article = Article.objects.create(title="Doomed", active=True)
    pk = article.pk
    es_client.reset_mock()

    with django_capture_on_commit_callbacks(execute=True):
        article.delete()

    es_client.delete.assert_called_once()
    assert es_client.delete.call_args.kwargs["id"] == pk
    es_client.index.assert_not_called()


def test_unregistered_model_is_ignored(es_client, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        plain = Plain.objects.create(name="nothing to see")
        plain.delete()

    es_client.index.assert_not_called()
    es_client.delete.assert_not_called()
