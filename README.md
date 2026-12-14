# django-elastic

[![CI](https://github.com/rangertaha/django-elastic/actions/workflows/ci.yml/badge.svg)](https://github.com/rangertaha/django-elastic/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://rangertaha.github.io/django-elastic/coverage.json)](https://github.com/rangertaha/django-elastic/actions/workflows/pages.yml)
[![PyPI](https://img.shields.io/pypi/v/django-elastic)](https://pypi.org/project/django-elastic/)
[![Python](https://img.shields.io/pypi/pyversions/django-elastic)](https://pypi.org/project/django-elastic/)
[![Docs](https://img.shields.io/badge/docs-github.io-blue)](https://rangertaha.github.io/django-elastic/)
[![License](https://img.shields.io/github/license/rangertaha/django-elastic)](https://github.com/rangertaha/django-elastic/blob/master/LICENSE)

Django model mapping and a flexible indexer for Elasticsearch. You declare an
indexer for a model and django-elastic keeps the index in sync on every save
and delete.

* Simple way to index/delete/update Django models
* Queries Elasticsearch only, not hitting the Django database
* Builds the mapping from the model fields, and lets you override any field
  with `elasticsearch.dsl` field types
* `clean_<field>` methods to change values before they're indexed
* `indexable()` to decide per instance whether it's indexed

Docs: https://rangertaha.github.io/django-elastic/

## Requirements

* Python 3.12+
* [Django](https://www.djangoproject.com/) 5.2
* [Elasticsearch](https://www.elastic.co/elasticsearch) with the
  `elasticsearch` 9.x client

## Installation

```bash
pip install django-elastic
```

## Configuration

Add `delastic` to your `INSTALLED_APPS`:

```python
INSTALLED_APPS = [
    # ...
    "delastic",
]
```

The connection settings are optional. These are the defaults:

```python
DJANGO_ELASTIC = {
    "hosts": ["localhost"],
    "port": 9200,
    "scheme": "http",
    "index": "django",
}
```

## Usage

Given a model:

```python
class Article(models.Model):
    title = models.CharField(max_length=500)
    desc = models.TextField(blank=True)
    created = models.DateTimeField(null=True)
    image = models.URLField(blank=True)
    active = models.BooleanField(default=True)
```

put an indexer in your app's `indexer.py` or `indexers.py`:

```python
from elasticsearch.dsl import Text

from delastic.indexer import ModelIndex

from .models import Article


class ArticleIndex(ModelIndex):
    title = Text(analyzer="keyword")

    class Meta:
        model = Article
        index = "news"
        fields = ["title", "desc", "created"]

    def clean_title(self):
        return self.instance.title.strip()

    def indexable(self):
        return self.instance.active
```

Saving an `Article` now indexes it, and deleting it removes the document. When
`indexable()` returns `False` the document is removed instead of indexed.

Search through the indexer with an `elasticsearch.dsl` `Search`:

```python
results = ArticleIndex.search().query("match", title="django").execute()
```

Create the index and mapping, then index the rows you already have:

```bash
python manage.py create_elastic_mapping
python manage.py create_elastic_index
```

All the indexer options and signals are in the
[docs](https://rangertaha.github.io/django-elastic/usage.html).

## Example

`example/` is a small project that reads RSS feeds into an `Article` model and
indexes them. It needs a running Elasticsearch on localhost:9200, plus
`feedparser` and `python-dateutil` for the feed command.

```bash
cd example
python manage.py migrate
python manage.py get_articles
python manage.py runserver
```

## Development

```bash
uv sync --group dev --extra docs
uv run pytest --cov
```

The tests mock Elasticsearch, so no cluster is needed. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the rest of the checks.

## TODO

* Search view with Elasticsearch pagination and filters
* More than one model per index
