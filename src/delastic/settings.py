"""Settings, read from ``DJANGO_ELASTIC`` in the Django settings.

They are read on every use, so ``override_settings`` works in tests.
"""

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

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


def _node(host, scheme, port, port_set=True):
    if isinstance(host, dict):
        # The client needs all three; fill in the configured defaults
        return {"scheme": scheme, "port": port, **host}
    if not isinstance(host, str):
        return host  # e.g. a NodeConfig, passed to the client as is
    host = host.strip()
    if "@" in host and "://" not in host:
        # user:password@es1: a name like any other, so it gets the port
        host, port_set = f"{scheme}://{host}", True
    if "://" in host:
        # A URL without a port gets the configured one, like a bare name.
        # Without a ``port`` setting an https URL keeps the client's 443
        # (hosted clusters); the client refuses http ones without a port.
        parts = urlsplit(host)
        if (
            parts.port is None
            and parts.hostname
            and (port_set or parts.scheme != "https")
        ):
            return urlunsplit(parts._replace(netloc=f"{parts.netloc}:{port}"))
        return host
    host, slash, path = host.partition("/")  # es1/prefix behind a proxy
    path = (slash + path).rstrip("/")
    if re.search(r"(^[^:]+|\])(:\d+)$", host):
        return f"{scheme}://{host}{path}"  # has a port: es1:9201, [::1]:9201
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"  # a bare IPv6 address
    return f"{scheme}://{host}:{port}{path}"


def elastic_hosts():
    """Normalise the configured hosts into the nodes expected by the
    elasticsearch 8.x/9.x client (e.g. ``http://localhost:9200``).

    A host can be a name (``es1``), a name and port (``es1:9201``), a URL
    (one without a port gets the ``port`` setting; ``https`` URLs keep 443
    unless ``port`` is set), or a dict the client accepts (``{"host": ..., "port": ...}``).
    """
    conf = get_settings()
    hosts = conf["hosts"]
    if isinstance(hosts, (str, dict)):
        hosts = [hosts]
    user = getattr(settings, "DJANGO_ELASTIC", None) or {}
    port_set = user.get("port") is not None
    if conf["port"] is None:
        conf["port"] = DEFAULTS["port"]
    return [_node(host, conf["scheme"], conf["port"], port_set) for host in hosts]
