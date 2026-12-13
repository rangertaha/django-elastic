"""Minimal Django settings for the django-elastic test suite.

No live Elasticsearch is ever contacted: every test replaces the client
with a mock (see ``tests/conftest.py``).
"""

SECRET_KEY = "test-secret-key-not-for-production"

DEBUG = True

USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    },
    # For tests of .using(); nothing is routed here by default
    "other": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    },
}

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "delastic",
    "tests.testapp",
]

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
    }
]

DJANGO_ELASTIC = {
    "hosts": ["localhost"],
    "port": 9200,
    "scheme": "http",
    "index": "test-index",
}
