# Usage

## Settings

Add `delastic` to `INSTALLED_APPS`:

```python
INSTALLED_APPS = [
    # ...
    "delastic",
]
```

The connection is set with `DJANGO_ELASTIC`. These are the defaults:

```python
DJANGO_ELASTIC = {
    "hosts": ["localhost"],
    "port": 9200,
    "scheme": "http",
    "index": "django",
}
```

`hosts` can be a single host or a list. A plain host name gets `scheme` and
`port`, `host:port` keeps its own port, and full URLs like
`https://es1.example.com:9243` or node dicts are passed to the client as they
are.

## Indexers

An indexer maps one model to documents in an index. Put indexers in an
`indexer.py` or `indexers.py` module of an installed app and they are loaded
when Django starts.

```python
from delastic.indexer import ModelIndex

from .models import Article


class ArticleIndex(ModelIndex):
    class Meta:
        model = Article
```

From then on, saving an `Article` indexes it and deleting one removes its
document. The document id is the model's primary key.

The mapping is built from the model fields:

* `CharField`, `TextField` and their subclasses (`SlugField`, `URLField`,
  `EmailField`, ...) map to `text`
* `DateField` and `DateTimeField` map to `date`
* `IntegerField`, `SmallIntegerField`, `PositiveIntegerField` and
  `PositiveSmallIntegerField` map to `integer`
* `BigIntegerField` and `PositiveBigIntegerField` map to `long`
* `FloatField` maps to `float` and `DecimalField` to `double`
* `BooleanField` maps to `boolean`

The default auto-created `id` and relations aren't mapped. Each document also gets
a `timestamp` with the time it was indexed.

## Indexer options

```python
from elasticsearch import Elasticsearch
from elasticsearch.dsl import Keyword, Text

from delastic.indexer import ModelIndex

from .models import Article


class ArticleIndex(ModelIndex):
    title = Text(analyzer="keyword")
    source = Keyword()

    class Meta:
        model = Article
        client = Elasticsearch("http://localhost:9200")
        index = "news"
        fields = ["title", "desc", "created"]
        exclude = ["image"]

    def clean_title(self):
        return self.instance.title.strip()

    def clean_source(self):
        return self.instance.url.split("/")[2]

    def indexable(self):
        return self.instance.active
```

`Meta` takes these options:

* `model`: the Django model to index
* `client`: an `Elasticsearch` client, built from `DJANGO_ELASTIC` if not set
* `index`: the index name, `DJANGO_ELASTIC["index"]` if not set
* `fields`: only map these model fields
* `exclude`: never map these fields

Fields declared on the indexer with `elasticsearch.dsl` field types override
the ones built from the model, and can add fields the model doesn't have. A
`clean_<field>` method gives the value for that field; otherwise the model
attribute of the same name is used.

When `indexable()` returns `False` the instance isn't indexed, and its document
is removed if there is one.

## Search

`search()` returns an `elasticsearch.dsl` `Search` for the indexer's client and
index:

```python
results = ArticleIndex.search().query("match", title="django").execute()
for hit in results:
    print(hit.meta.id, hit.title)
```

## Management commands

Create the index and mapping for every indexer:

```bash
python manage.py create_elastic_mapping
```

Index every instance of the indexed models, for example after adding an indexer
to a model that already has rows:

```bash
python manage.py create_elastic_index
```

## Signals

`delastic.signals` has `pre_index`, `post_index`, `pre_delete` and
`post_delete`. They are sent with the indexer as `sender` and the model
instance as `instance`:

```python
from django.dispatch import receiver

from delastic.signals import post_index


@receiver(post_index)
def indexed(sender, instance, **kwargs):
    print("indexed", instance.pk)
```
