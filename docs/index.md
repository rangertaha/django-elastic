# django-elastic

Django model mapping and a flexible indexer for Elasticsearch. You declare an
indexer for a model and django-elastic keeps the Elasticsearch index in sync on
every save and delete.

```bash
pip install django-elastic
```

It needs Python 3.12+, Django 5.2 and the `elasticsearch` 9.x client.

```{toctree}
:maxdepth: 2

usage
api
changelog
```
