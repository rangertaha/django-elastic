"""Tests for IndexedQuerySet / IndexedManager (Elasticsearch mocked)."""

from unittest import mock

import pytest

from delastic import managers
from tests.testapp.models import Story

pytestmark = pytest.mark.django_db


@pytest.fixture
def stories(django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        return [Story.objects.create(title=f"s{i}") for i in range(3)]


def _ops(bulk):
    return sorted((a["_op_type"], a["_id"]) for a in bulk.actions)


def test_update_reindexes_matched_rows(
    stories, bulk, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        # The update moves the rows out of the filter; they must still be
        # reindexed (here: removed, since they're no longer published)
        rows = Story.objects.filter(published=True, pk__lte=stories[1].pk).update(
            published=False
        )
    assert rows == 2
    assert _ops(bulk) == [("delete", stories[0].pk), ("delete", stories[1].pk)]


def test_update_waits_for_commit(stories, bulk, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        Story.objects.update(title="x")
    assert bulk.actions == []
    for callback in callbacks:
        callback()
    assert {a["_source"]["title"] for a in bulk.actions} == {"x"}


def test_bulk_create_indexes_new_rows(bulk, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        created = Story.objects.bulk_create([Story(title="a"), Story(title="b")])
    assert _ops(bulk) == [("index", s.pk) for s in created]


def test_bulk_update_reindexes(stories, bulk, django_capture_on_commit_callbacks):
    for story in stories:
        story.title = "renamed"
    with django_capture_on_commit_callbacks(execute=True):
        Story.objects.bulk_update(stories, ["title"])
    assert len(bulk.actions) == 3
    assert {a["_source"]["title"] for a in bulk.actions} == {"renamed"}


def test_large_updates_are_batched(stories, bulk, django_capture_on_commit_callbacks):
    with (
        mock.patch.object(managers, "REINDEX_BATCH", 2),
        django_capture_on_commit_callbacks(execute=True),
    ):
        Story.objects.update(title="y")
    assert len(bulk.calls) == 2  # 3 rows in batches of 2
    assert len(bulk.actions) == 3


def test_nothing_matched_sends_nothing(bulk, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        Story.objects.filter(pk=-1).update(title="z")
    assert callbacks == []
    assert bulk.actions == []
