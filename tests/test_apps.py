"""Tests for app config loading and package imports."""

import os
import subprocess
import sys
from importlib.metadata import version

from django.apps import apps


def test_app_config_is_loaded():
    config = apps.get_app_config("delastic")
    assert config.name == "delastic"
    assert apps.is_installed("delastic")


def run_python(code, **env_overrides):
    env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


# These run in a fresh interpreter because the test modules import the
# indexers and receivers themselves.
def test_indexer_modules_are_autodiscovered():
    code = (
        "import django; django.setup()\n"
        "from delastic.indexer import ModelIndex\n"
        "models = [m for m in ModelIndex.registry if not isinstance(m, str)]\n"
        "print(sorted(m.__name__ for m in models))"
    )
    result = run_python(code, DJANGO_SETTINGS_MODULE="tests.settings")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "['Article', 'Typed']"


def test_receivers_connected_on_ready():
    code = (
        "import django; django.setup()\n"
        "from django.db.models.signals import post_delete, post_save\n"
        "for signal in (post_save, post_delete):\n"
        "    print(sorted(r[1]().__module__ for r in signal.receivers))"
    )
    result = run_python(code, DJANGO_SETTINGS_MODULE="tests.settings")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert "delastic.tasks" in lines[0]
    assert "delastic.tasks" in lines[1]


def test_package_imports_without_django_settings():
    result = run_python("import delastic; print(delastic.__version__)")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == version("django-elastic")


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
