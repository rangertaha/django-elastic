"""Tests for app config loading and package imports."""

import pytest
from django.apps import apps


def test_app_config_is_loaded():
    config = apps.get_app_config("delastic")
    assert config.name == "delastic"
    assert apps.is_installed("delastic")


def test_receivers_connected_on_ready():
    from django.db.models.signals import post_delete, post_save

    from delastic.tasks import es_index_instance
    from tests.testapp.models import Article, Plain, ProxyArticle

    # disconnect() reports whether the receiver was connected
    assert post_save.disconnect(dispatch_uid="delastic.es_index_instance")
    post_save.connect(es_index_instance, dispatch_uid="delastic.es_index_instance")

    # Deletes only for indexed models (and their proxies), so the others
    # keep Django's fast deletes
    assert post_delete.has_listeners(Article)
    assert post_delete.has_listeners(ProxyArticle)
    assert not post_delete.has_listeners(Plain)


@pytest.mark.django_db
def test_unindexed_models_keep_fast_deletes(django_assert_num_queries):
    from tests.testapp.models import Measured

    Measured.objects.bulk_create([Measured() for _ in range(50)])
    with django_assert_num_queries(1):
        Measured.objects.all().delete()


def test_version_exposed():
    import delastic

    assert isinstance(delastic.__version__, str)


def test_signals_importable():
    from delastic import signals

    for name in (
        "pre_index",
        "post_index",
        "pre_delete",
        "post_delete",
        "mapping_pre_index",
        "mapping_post_index",
        "mapping_pre_delete",
        "mapping_post_delete",
    ):
        assert hasattr(signals, name)
