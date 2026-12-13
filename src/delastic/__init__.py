"""django-elastic: map and index Django models in Elasticsearch.

Add ``delastic`` to ``INSTALLED_APPS``; its app config connects the
``post_save``/``post_delete`` receivers in :mod:`delastic.tasks`.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("django-elastic")
except PackageNotFoundError:  # running from a source tree
    __version__ = "0.0.0"
