"""Tests for the delastic system checks."""

from unittest import mock

from delastic.checks import check_shared_indexes
from delastic.indexer import ModelIndex
from tests.testapp.indexers import MOCK_ES
from tests.testapp.models import Plain


def test_no_errors_for_the_test_indexers():
    assert check_shared_indexes() == []


def test_two_models_in_one_index_is_an_error():
    class PlainIndex(ModelIndex):
        class Meta:
            model = Plain
            client = MOCK_ES
            index = "test-articles"  # same as ArticleIndex

    try:
        errors = check_shared_indexes()
        assert [e.id for e in errors] == ["delastic.E001"]
        assert "test-articles" in errors[0].msg
    finally:
        del ModelIndex.registry[Plain]


def test_same_index_name_on_another_cluster_is_fine():
    class PlainIndex(ModelIndex):
        class Meta:
            model = Plain
            client = mock.MagicMock()
            index = "test-articles"

    try:
        assert check_shared_indexes() == []
    finally:
        del ModelIndex.registry[Plain]
