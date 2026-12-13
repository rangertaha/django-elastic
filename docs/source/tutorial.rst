Tutorial
========

Installation
------------

.. code-block:: bash

    pip install django-elastic


Settings
--------

.. code-block:: python

    INSTALLED_APPS = (
        ...
        'delastic',
    )

Optional Elasticsearch settings; the defaults are:

.. code-block:: python

    DJANGO_ELASTIC = {
        'hosts': ['localhost'],
        'port': 9200,
        'scheme': 'http',
        'index': 'django',  # prefix for the per-model index names
        'options': {},      # extra Elasticsearch() arguments, e.g. api_key
    }


Model
-----

An example model

.. code-block:: python

    class Article(models.Model):
        title = models.CharField(max_length=500, blank=True, null=True)
        desc = models.TextField(blank=True, null=True)
        created = models.DateTimeField(blank=True, null=True)
        updated = models.DateTimeField(blank=True, null=True)
        image = models.URLField(max_length=500, blank=True, null=True)
        url = models.URLField(max_length=500, blank=True, null=True)

        active = models.BooleanField(default=True)

        def __str__(self):
            return self.title or ''


Indexer
-------

The simplest indexer for the model. Every save and delete of an ``Article``
now updates the ``django-news-article`` index (for a ``news`` app). Put it in
the app's ``indexers.py``, which is imported at startup. See :doc:`indexers`
for the options.

.. code-block:: python

    from delastic.indexer import ModelIndex

    class ArticleIndex(ModelIndex):
        class Meta:
            model = Article

View
----

Search the index from a view; see :doc:`views`.

.. code-block:: python

    from delastic.views import SearchView

    class ArticleSearch(SearchView):
        indexer = ArticleIndex
        template_name = 'news/search.html'




Management Commands
-------------------

Create the mapping in elasticsearch (``--delete`` drops each index first)

.. code-block:: bash

    ./manage.py create_elastic_mapping
    ./manage.py create_elastic_mapping --delete


Index models in elasticsearch, all of them or only the ones named

.. code-block:: bash

    ./manage.py create_elastic_index
    ./manage.py create_elastic_index news.article --batch-size 1000

