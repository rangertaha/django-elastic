"""Settings, read from ``DJANGO_ELASTIC`` in the Django settings.

They are read on every use, so ``override_settings`` works in tests.
"""

import re
from typing import Any

from django.conf import settings

DEFAULTS: dict[str, Any] = {
    "hosts": ["localhost"],
    "port": 9200,
    "scheme": "http",
    "index": "django",
    # Extra keyword arguments for the default Elasticsearch() client
    "options": {},
}


def get_settings() -> dict[str, Any]:
    """The defaults merged with the project's ``DJANGO_ELASTIC``."""
    conf = {**DEFAULTS, **(getattr(settings, "DJANGO_ELASTIC", None) or {})}
    conf["options"] = conf["options"] or {}
    return conf


def __getattr__(name):
    # ``DJANGO_ELASTIC`` was a module-level dict before settings were read
    # lazily; keep it importable.
    if name == "DJANGO_ELASTIC":
        return get_settings()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _node(host, scheme, port):
    if isinstance(host, dict):
        # The client needs all three; fill in the configured defaults
        return {"scheme": scheme, "port": port, **host}
    if not isinstance(host, str):
        return host  # e.g. a NodeConfig, passed to the client as is
    if "://" in host:
        return host
    if re.search(r"(^[^:]+|\])(:\d+)$", host):
        return f"{scheme}://{host}"  # already has a port: es1:9201, [::1]:9201
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"  # a bare IPv6 address
    return f"{scheme}://{host}:{port}"


def elastic_hosts():
    """Normalise the configured hosts into the nodes expected by the
    elasticsearch 8.x/9.x client (e.g. ``http://localhost:9200``).

    A host can be a name (``es1``), a name and port (``es1:9201``), a URL,
    or a dict the client accepts (``{"host": ..., "port": ...}``).
    """
    conf = get_settings()
    hosts = conf["hosts"]
    if isinstance(hosts, (str, dict)):
        hosts = [hosts]
    return [_node(host, conf["scheme"], conf["port"]) for host in hosts]
