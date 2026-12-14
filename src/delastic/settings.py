"""Default settings, overridable via ``DJANGO_ELASTIC`` in Django settings."""

from typing import Any
from urllib.parse import urlsplit

from django.conf import settings

PROJECT_SETTINGS = getattr(settings, "DJANGO_ELASTIC", None)

DJANGO_ELASTIC: dict[str, Any] = {
    "hosts": ["localhost"],
    "port": 9200,
    "scheme": "http",
    "index": "django",
}

if PROJECT_SETTINGS:
    DJANGO_ELASTIC.update(PROJECT_SETTINGS)


def _has_port(host):
    try:
        return urlsplit(f"//{host}").port is not None
    except ValueError:
        return False


def elastic_hosts():
    """Turn the configured hosts into node URLs for the Elasticsearch client.

    ``hosts`` may be a single host or a list. Plain host names get the
    configured ``scheme`` and ``port``; ``host:port`` keeps its own port, and
    full URLs and node dicts are passed through unchanged.
    """
    scheme = DJANGO_ELASTIC.get("scheme", "http")
    port = DJANGO_ELASTIC.get("port", 9200)
    hosts = DJANGO_ELASTIC.get("hosts", [])
    if isinstance(hosts, str | dict):
        hosts = [hosts]
    nodes = []
    for host in hosts:
        if not isinstance(host, str) or "://" in host:
            nodes.append(host)
        elif _has_port(host):
            nodes.append(f"{scheme}://{host}")
        else:
            nodes.append(f"{scheme}://{host}:{port}")
    return nodes
