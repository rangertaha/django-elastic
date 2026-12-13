"""Tests for app config loading and package imports."""

from django.apps import apps


def test_app_config_is_loaded():
    config = apps.get_app_config("delastic")
    assert config.name == "delastic"
    assert apps.is_installed("delastic")


def test_receivers_connected_on_ready():
    from django.db.models.signals import post_delete, post_save

    from delastic.tasks import es_delete_instance, es_index_instance

    for signal, receiver, uid in (
        (post_save, es_index_instance, "delastic.es_index_instance"),
        (post_delete, es_delete_instance, "delastic.es_delete_instance"),
    ):
        # disconnect() reports whether the receiver was connected
        assert signal.disconnect(dispatch_uid=uid)
        signal.connect(receiver, dispatch_uid=uid)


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
