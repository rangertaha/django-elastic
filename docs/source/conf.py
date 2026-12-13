"""Sphinx configuration for django-elastic."""

import os
import sys
from importlib.metadata import version as package_version

import django

# autodoc imports the package, which needs Django settings
sys.path.insert(0, os.path.abspath("../.."))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tests.settings")
django.setup()

project = "django-elastic"
author = "Rangertaha"
copyright = "2016, Rangertaha"
release = package_version("django-elastic")
version = ".".join(release.split(".")[:2])

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.intersphinx",
    "sphinx.ext.viewcode",
]
autodoc_member_order = "bysource"

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "django": (
        "https://docs.djangoproject.com/en/stable/",
        "https://docs.djangoproject.com/en/stable/_objects/",
    ),
}

html_theme = "alabaster"
exclude_patterns = ["_build"]
