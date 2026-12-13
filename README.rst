django-elastic
==============

.. image:: https://github.com/rangertaha/django-elastic/actions/workflows/ci.yml/badge.svg
    :target: https://github.com/rangertaha/django-elastic/actions/workflows/ci.yml
    :alt: CI status

.. image:: https://img.shields.io/pypi/v/django-elastic.svg
    :target: https://pypi.org/project/django-elastic/
    :alt: PyPI version

.. image:: https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue.svg
    :target: https://pypi.org/project/django-elastic/
    :alt: Supported Python versions

.. image:: https://img.shields.io/badge/django-5.2%20%7C%206.0%20%7C%206.1-blue.svg
    :target: https://pypi.org/project/django-elastic/
    :alt: Supported Django versions

.. image:: https://img.shields.io/badge/license-MIT-blue.svg
    :target: https://github.com/rangertaha/django-elastic/blob/master/LICENSE
    :alt: MIT License

Django model mapping and a flexible indexer for Elasticsearch. Declare an
indexer per model and django-elastic keeps the Elasticsearch index in sync
automatically on every save and delete.

* Simple way to index/delete/update Django models
* Queries Elasticsearch only, without hitting the Django database
* Builds the mapping from the model's fields by default; override any field,
  or add new ones, with ``elasticsearch.dsl`` field types
* Clean/override field values before indexing (``clean_<field>`` methods)
* Decide per instance whether it should be indexed (``indexable()``)
* A ``SearchView`` with Elasticsearch-side pagination and filters
* An ``IndexedManager`` that also reindexes ``QuerySet.update()`` and
  ``bulk_create()``

Requires Python 3.12+, Django 5.2, 6.0 or 6.1, and the ``elasticsearch`` 9.x client
(the DSL is bundled as ``elasticsearch.dsl``).


Installation
------------

.. code-block:: bash

    pip install django-elastic


Quickstart
----------

Add ``delastic`` to your ``INSTALLED_APPS``:

.. code-block:: python

    INSTALLED_APPS = (
        # ...
        'delastic',
    )

Optionally configure the Elasticsearch connection (the defaults are shown):

.. code-block:: python

    DJANGO_ELASTIC = {
        'hosts': ['localhost'],
        'port': 9200,
        'scheme': 'http',
        'index': 'django',
        'options': {},  # extra Elasticsearch() arguments, e.g. api_key
    }

A host can be a name (``es1``), ``name:port``, a URL, or a dict the
``elasticsearch`` client accepts. Names and URLs without a port get
``port``; an ``https`` URL keeps the standard 443 unless ``port`` is set.
For Elastic Cloud, put ``cloud_id`` (and ``api_key``) in ``options``;
``hosts`` is then ignored.

Each model gets its own index, named ``<index>-<app_label>-<model_name>``
(``django-news-article``), unless its indexer sets ``Meta.index``.

Given a model:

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

the simplest indexer is the one below, in the app's ``indexers.py`` (loaded
automatically at startup). It maps every supported model field (text,
dates, numbers, booleans, UUIDs, IP addresses):

.. code-block:: python

    from delastic.indexer import ModelIndex

    class ArticleIndex(ModelIndex):
        class Meta:
            model = Article

From then on, saving or deleting an ``Article`` updates Elasticsearch
automatically via ``post_save``/``post_delete`` signal receivers, once the
database transaction commits. Bulk queryset operations send no signals; to
reindex those too, give the model ``objects = IndexedManager()`` from
``delastic.managers``.


Indexer options
---------------

For more control:

.. code-block:: python

    from elasticsearch import Elasticsearch
    from elasticsearch.dsl import Keyword, Text

    from delastic.indexer import ModelIndex

    class ArticleIndex(ModelIndex):
        # Searchable by word, plus an exact copy for sorting and filtering
        # (``title.raw``)
        title = Text(analyzer='english', fields={'raw': Keyword()})
        desc = Text()

        class Meta:
            model = Article
            client = Elasticsearch('http://localhost:9200')
            index = 'news'
            fields = ['title', 'desc', 'created']
            exclude = ['image']

        # Clean/modify the 'title' field before indexing. Methods named
        # 'clean_<field>' override the model attribute of the same name.
        def clean_title(self):
            return self.instance.title

        # Fields declared on the indexer that the model doesn't have are
        # added to the mapping and filled by their clean_<field> method.
        # summary = Text()
        # def clean_summary(self):
        #     return self.instance.desc[:200]

        # If this returns False, the instance is not indexed (and any
        # existing document for it is removed from the index).
        def indexable(self):
            return self.instance.active

``Meta.fields`` limits the model fields that are mapped and indexed;
``Meta.exclude`` removes fields from that set.

Search through the indexer with an ``elasticsearch.dsl`` ``Search`` object:

.. code-block:: python

    search = ArticleIndex.search().query('match', title='django')


Search view
-----------

``SearchView`` is a ``ListView`` over Elasticsearch hits. ``?q=`` runs a
``multi_match`` over the text and keyword fields (or ``search_fields``),
each of ``filter_fields`` present in the query string narrows the results
(all of the value's words on text fields, the exact value otherwise), and
pages are
fetched from Elasticsearch:

.. code-block:: python

    from delastic.views import SearchView

    class ArticleSearch(SearchView):
        indexer = ArticleIndex
        search_fields = ['title^2', 'desc']
        filter_fields = ['category']
        paginate_by = 20
        template_name = 'news/search.html'

The template gets ``hits`` (``hit.title``, ``hit.meta.score``), ``page_obj``,
``paginator``, ``query`` and ``filters``. A plain default template ships as
``delastic/search.html``. Paging stops at Elasticsearch's 10,000-hit window;
set ``max_results`` if you raised ``index.max_result_window``.


Management commands
-------------------

Create the mapping for every registered indexer. ``--delete`` drops each
index first, removing all of its documents:

.. code-block:: bash

    ./manage.py create_elastic_mapping
    ./manage.py create_elastic_mapping --delete

Index all registered models, or only the ones named, through the bulk API
(``--batch-size`` rows per request, 500 by default). Documents whose row no
longer exists are removed too, unless you pass ``--no-prune``:

.. code-block:: bash

    ./manage.py create_elastic_index
    ./manage.py create_elastic_index news.article --batch-size 1000


Signals
-------

``delastic.signals`` exposes ``pre_index``, ``post_index``, ``pre_delete``,
and ``post_delete`` so you can hook into the indexing lifecycle:

.. code-block:: python

    from django.dispatch import receiver
    from delastic.signals import pre_index

    @receiver(pre_index, sender=ArticleIndex)
    def pre_index_handler(sender, instance, indexer, **kwargs):
        ...

``mapping_pre_index`` / ``mapping_post_index`` and ``mapping_pre_delete`` /
``mapping_post_delete`` are sent when an index's mapping is created or the
index is dropped.


Example project
---------------

A runnable demo lives in ``example/`` (an RSS-feed reader that indexes
articles). From a source checkout:

.. code-block:: bash

    pip install -e . --group example
    cd example
    python manage.py migrate
    python manage.py create_elastic_mapping
    python manage.py get_articles
    python manage.py create_elastic_index
    python manage.py runserver


Development
-----------

.. code-block:: bash

    pip install -e . --group dev   # needs pip 25.1+
    pytest            # Elasticsearch is mocked; no cluster needed
    ruff check . && ruff format --check .
    mypy
    sphinx-build -W -b html docs/source docs/build/html


License
-------

MIT -- see ``LICENSE``.
