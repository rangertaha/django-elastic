"""Tests for delastic.settings."""

from django.test import override_settings

from delastic import settings as delastic_settings


def test_defaults_merged_with_project_settings():
    # tests/settings.py overrides only the index name; the rest fall back
    # to the library defaults.
    conf = delastic_settings.get_settings()
    assert conf["index"] == "test-index"
    assert conf["hosts"] == ["localhost"]
    assert conf["port"] == 9200
    assert conf["scheme"] == "http"
    assert conf["options"] == {}


def test_module_level_dict_still_importable():
    from delastic.settings import DJANGO_ELASTIC

    assert DJANGO_ELASTIC["index"] == "test-index"


def test_override_settings_is_picked_up():
    with override_settings(DJANGO_ELASTIC={"index": "other"}):
        assert delastic_settings.get_settings()["index"] == "other"
    assert delastic_settings.get_settings()["index"] == "test-index"


def test_elastic_hosts_builds_node_urls():
    assert delastic_settings.elastic_hosts() == ["http://localhost:9200"]


def test_elastic_hosts_custom_scheme_and_port():
    overrides = {"hosts": ["es.example.com"], "scheme": "https", "port": 9243}
    with override_settings(DJANGO_ELASTIC=overrides):
        assert delastic_settings.elastic_hosts() == ["https://es.example.com:9243"]


def test_elastic_hosts_passes_through_full_urls():
    overrides = {"hosts": ["https://node1:9200", "localhost"]}
    with override_settings(DJANGO_ELASTIC=overrides):
        assert delastic_settings.elastic_hosts() == [
            "https://node1:9200",
            "http://localhost:9200",
        ]
