# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `create_elastic_mapping` now creates (or updates) the mapping for every
  registered indexer. `--delete` drops each index first so it is rebuilt
  from scratch.
- `create_elastic_index` takes optional `app_label.Model` arguments to index
  only those models, and streams rows with `.iterator()`.
- `ModelIndex.update()` indexes an instance, or deletes it when
  `indexable()` is false. The signal receiver and `create_elastic_index`
  both use it. `indexable()` now has a default that returns `True`.
- More Django field types are mapped automatically: booleans, integers,
  big integers and auto fields, floats, decimals, UUIDs and IP addresses.
  Subclasses are matched too, so `URLField`, `EmailField` and `SlugField`
  map to `text`.
- Fields declared on an indexer that don't exist on the model are added to
  the mapping and filled by their `clean_<field>` method.
- `delastic.views.SearchView`: a `ListView` over Elasticsearch hits with a
  `?q=` multi-match query, `filter_fields` term filters, `ordering`, and
  pagination done by Elasticsearch. Ships a plain `delastic/search.html`.
- `IndexMeta.drop()` deletes an indexer's index.
- The `mapping_pre_index` / `mapping_post_index` / `mapping_pre_delete` /
  `mapping_post_delete` signals, declared since 0.0.1, are now sent around
  `init()` and `drop()`.
- System check `delastic.E001` reports two models writing to one index.
- `DJANGO_ELASTIC["options"]`: extra arguments for the default
  `Elasticsearch()` client, such as `api_key`, `basic_auth` or `ca_certs`.
  Elasticsearch 8+ has security on by default, so the default client
  couldn't reach a stock cluster before.
- `ModelIndex.bulk_update(instances, chunk_size=500)` indexes or removes
  many instances through the bulk API, sending the same signals as
  `update()`. `create_elastic_index` uses it, with `--batch-size`, and
  exits with an error listing any documents that failed.
- `ModelIndex.document()` returns the document body sent to Elasticsearch.
- `SearchView.max_results` (default 10,000) and `SearchPaginator`.
- `delastic.settings.get_settings()`.
- `delastic.managers.IndexedQuerySet` / `IndexedManager`: reindex the
  rows touched by `QuerySet.update()`, `bulk_create()` and `bulk_update()`,
  which send no model signals, after the transaction commits.
- `ModelIndex.indexers_for_model()` / `indexers_for_instance()`.
- `create_elastic_index` removes documents whose row no longer exists
  (`--no-prune` to keep them), so it can repair an index after an outage.
  Also available as `ModelIndex.prune()`.
- `ModelIndex.sync_rows(pks)` / `sync_row(pk)`: bring documents in line
  with the rows as committed.
- `{% load delastic %}` with a `hit_fields` filter for search templates.
- System check `delastic.E002` reports `DJANGO_ELASTIC` settings the client
  can't use.
- Tests against a live Elasticsearch (`tests/test_integration.py`, opt-in
  with `DELASTIC_ES_URL`); CI runs them against Elasticsearch 9.6.
- `delastic.__version__`.
- Sphinx docs for indexers and the search view; CI builds them with
  warnings as errors, and checks the sdist and wheel with `twine check`,
  `check-wheel-contents` and `validate-pyproject`.
- Django 6.0 and 6.1 support; CI runs every Python / Django pair.

- **Test suite** (previously none): pytest + pytest-django covering the
  indexer registry and model-to-mapping translation, document cleaning,
  save/delete with signals, the settings host normalization, app config
  loading, and both management commands. All Elasticsearch interaction is
  mocked — the suite runs fully offline. Coverage of `delastic` went from
  0% to 97%.
- **CI workflow** (`.github/workflows/ci.yml`): pytest, Ruff (lint +
  format check), and mypy across Python 3.12 / 3.13 / 3.14 on pushes and
  pull requests to `master`.
- GitHub Actions workflow to publish to PyPI via Trusted Publishing (OIDC)
  when a `v*` tag is pushed, with a manual TestPyPI run
  (`.github/workflows/publish.yml`).
- Ruff lint/format and mypy configuration in `pyproject.toml`, plus a
  `dev` dependency group (pytest, pytest-django, pytest-cov, ruff, mypy).
- Lightweight type annotations for the metaclass-injected indexer
  attributes (`_meta`, `fields`, `registry`) so mypy passes cleanly.

### Changed

- **Moved the package to the `src/` layout** (`delastic/` →
  `src/delastic/`). The installed import path is unchanged
  (`import delastic`); packaging, the example project, and docs were
  updated accordingly.
- **Packaging**: templates are declared as package data, the `dev`
  dependency group is split into `test`, `lint` and `docs` (PEP 735
  `include-group`), `MANIFEST.in` only lists what setuptools doesn't add
  itself, and the Sphinx config is down to the settings it uses, reading
  the version from the installed package.
- Development status classifier lowered to Beta.
- **Restructured the README**: what-it-is / install / quickstart within the
  first screenful, plus CI, PyPI, Python-version, and license badges, and a
  roadmap section flagging the unimplemented search view and
  `create_elastic_mapping` stub.
- Reformatted the codebase with `ruff format` and applied mechanical
  `ruff check --fix` cleanups (import sorting, modern syntax).
- **Python target raised to 3.12+** (SPEC 0): `requires-python = ">=3.12"`,
  classifiers now 3.12 / 3.13 / 3.14, and Ruff `target-version = "py312"`.
  Developed and smoke-tested on Python 3.14.
- **Dependencies bumped**: Django `>=5.2,<6.2` (5.2 LTS, 6.0 and 6.1) and elasticsearch `>=9.0,<10.0` (resolves to 9.4.1).
- Modernized code to the new baseline via pyupgrade (Ruff `UP` rules):
  removed `# -*- coding: utf-8 -*-` cookies, `class Foo(object)` →
  `class Foo:`, `str.format` → f-strings, and `datetime.now(timezone.utc)` →
  `datetime.now(UTC)`.
- **Python 2 → Python 3.** Modernized the whole codebase: `print`
  statements → `print()`, `__unicode__` → `__str__`, `dict.iteritems()` →
  `dict.items()`, `super(Cls, self)` → `super()`, `__metaclass__` →
  `metaclass=`, and bare `except:` → `except Exception:`.
- **Django 1.9 → Django 4.2–5.2 (LTS).** `MIDDLEWARE_CLASSES` → `MIDDLEWARE`,
  `django.conf.urls.url` → `django.urls.path`, removed `Signal(providing_args=…)`
  (removed in Django 4.0), `default_app_config` removed (auto-detected since
  3.2), dropped `TEMPLATE_DEBUG`/`USE_L10N`, set `USE_TZ = True` and
  `DEFAULT_AUTO_FIELD`.
- **elasticsearch 2.x → 8.18–9.x.** Switched from the standalone
  `elasticsearch-dsl` package to the bundled `elasticsearch.dsl`
  (`String` → `Text`, `InnerObjectWrapper` → `InnerDoc`, `DocType` →
  `Document`). Dropped the removed mapping `doc_type` parameter from
  `index`/`delete`/`Search`, switched `body=` → `document=`, and added scheme
  normalization so hosts resolve to node URLs (e.g. `http://localhost:9200`).
- Timestamps are now timezone-aware (`datetime.now(timezone.utc)`).
- Migrated from `setup.py` to a PEP 621 `pyproject.toml` (setuptools
  backend) and completed the metadata (keywords, changelog URL, SPDX
  license expression per PEP 639).
- Trimmed the sdist (no built docs HTML or `.pyc` files) and added project URLs.

### Fixed

- The index got the in-memory instance rather than the saved row: unsaved
  edits after `save(update_fields=...)` or later in the transaction were
  indexed, and on Django 5.2 a save with an `F()` expression failed to
  index. The row is now read back from the database on commit.
- Saving a multi-table child (`class FeaturedArticle(Article)`) never
  updated the parent model's index.
- Indexers were only registered once something imported them, so saves
  from a shell, a worker or `--skip-checks` commands weren't indexed. Each
  app's `indexers.py` is now imported at startup. The example's
  `indexer.py` is renamed to match.
- A `SearchView` filter value Elasticsearch can't parse (`?views=abc` on a
  number field) returned a server error. It now matches nothing.
- The default search template failed on documents with a field named
  `items`.
- Declaring `timestamp = Date()` on an indexer broke every save.
- Dict hosts without `scheme`/`port`, and bare IPv6 hosts (`::1`), built a
  client that failed; that failure also crashed `manage.py check`.

- A proxy model's indexer wasn't updated when the row was saved or
  deleted through the concrete model (or the other way round). Every
  indexer on the table is now updated. A proxy and its concrete model
  sharing one index is now reported by check `delastic.E001`.
- Indexing an instance loaded with `.only()`/`.defer()` ran one query per
  missing field; they're now loaded in one query.
- Deletes built the whole document, running `clean_<field>` methods on a
  row that no longer existed. `record` is now built on first use, and only
  saves use it.

- An Elasticsearch error during an on-commit update was raised after the
  database had committed, and stopped the project's other on-commit
  callbacks from running. It's now logged to the `delastic` logger.
- Hosts given as `name:port` got a second port (`http://es1:9201:9200`), and
  dict hosts were turned into strings. Both now reach the client intact.
- `'options': None` raised a `TypeError`.
- Without a model, the index name wasn't lowercased; Elasticsearch rejects
  uppercase index names.
- `SearchView` filters on `text` fields used `term`, which never matches
  analyzed text (`?title=New York` found nothing). They now use `match`.
- A model field named `timestamp` was overwritten by the indexing time.
- `create_elastic_mapping` printed a traceback when a mapping couldn't be
  updated in place; it now says to rerun with `--delete`.
- The example's `get_articles` stored naive datetimes under `USE_TZ`, and
  its `feedparser` / `python-dateutil` dependencies weren't declared (new
  `example` dependency group).

- Defining a second indexer for a model silently replaced the first. It
  now raises `ImproperlyConfigured`; subclassing the first still replaces
  it.
- Settings were read once at import, so `override_settings` had no effect.
  They're now read on use, and the shared client is rebuilt when
  `DJANGO_ELASTIC` changes. `delastic.settings.DJANGO_ELASTIC` still works.
- `create_elastic_index` sent one request per row. It now batches them.
- Search pages past Elasticsearch's `max_result_window` (10,000 hits)
  raised a server error. Paging now stops there and later pages are 404s.

- Index updates ran inside the database transaction, so a rolled-back save
  still left a document in Elasticsearch. They now run on commit.
- Two indexer classes with the same name (an `ArticleIndex` in two apps)
  shared one mapping, so the second indexed the first model's fields.
  Each indexer class now keeps its own mapping in `cls.mapping`.
- Subclassing an indexer without a `Meta` dropped the model, index and
  client, so the subclass silently indexed nothing. It now inherits them.
- Proxy model instances weren't indexed, and deleting one left its
  document behind. They now use the concrete model's indexer.
- `create_elastic_index` failed on models whose default manager isn't
  called `objects`.
- `'hosts': 'es1'` (a string instead of a list) was split into one host
  per character.
- Search page links dropped the filter parameters. The templates now use
  `{% querystring %}`.

- Every indexer defaulted to the same `django` index, so an `Article` and a
  `Comment` with the same primary key overwrote each other. The default is
  now one index per model: `<index>-<app_label>-<model_name>`. Set
  `Meta.index` to keep the old name.
- Each indexer without `Meta.client` built its own Elasticsearch client and
  connection pool; they now share one.
- The example app's template used `{% ifequal %}` (removed in Django 4.0),
  so the page failed to render. It now uses `SearchView`.

- `Meta.fields` and `Meta.exclude` were read but ignored. They now limit
  which model fields are mapped and indexed.
- `ModelIndex.delete()` swallowed every exception, hiding connection and
  auth errors. It now ignores only `NotFoundError`.
- The signal receivers were connected as a side effect of `import
  delastic`. They are now connected in `ElasticConfig.ready()`, with a
  `dispatch_uid` so they can't be registered twice.

- **License metadata mismatch**: `pyproject.toml` declared BSD-3-Clause
  while the repository `LICENSE` file has always been MIT (2016,
  rangertaha). The metadata and classifiers now say MIT; the `LICENSE`
  file itself is untouched.

### Removed

- `clean_id()` no longer looks up the instance's `ContentType` on every
  save or delete, and no longer sets the unused `content_type` and
  `django_id` attributes. `django.contrib.contenttypes` is not required.
- `delastic.es_index_instance` and `delastic.es_delete_instance` are no
  longer re-exported from the package; import them from `delastic.tasks`.
- Built Sphinx HTML (`docs/build/`) is no longer tracked in git.
- `requirements.txt`, which duplicated the dependencies in
  `pyproject.toml`.

- 19 unused imports (Ruff F401) across `delastic/indexer.py`, the
  management commands, and the example app. Imports kept for their
  side effects (indexer registration, package re-exports) are now
  explicitly marked with `noqa` and a comment.
- Dead code in the example `get_articles` command (unused `image` /
  `description` locals and the now-unneeded BeautifulSoup import).

## [0.0.1] - 2016-08-03

_Reconstructed from git history (2016-07-18 – 2016-08-06) and the PyPI
release uploaded on 2016-08-03._

### Added

- Initial release: `ModelIndex` indexer that maps Django models to
  Elasticsearch documents, with `clean_<field>` overrides and an
  `indexable()` hook.
- Automatic index sync via `post_save`/`post_delete` signal receivers.
- Indexing lifecycle signals (`pre_index`, `post_index`, `pre_delete`,
  `post_delete`, and mapping variants).
- Management commands `create_elastic_index` and `create_elastic_mapping`
  (the latter a stub).
- `DJANGO_ELASTIC` settings with defaults (hosts, port, index).
- Example project (`example/`) with an RSS-fed `Article` model and
  indexer, and Sphinx documentation skeleton (`docs/`).

[Unreleased]: https://github.com/rangertaha/django-elastic/compare/master...HEAD
[0.0.1]: https://pypi.org/project/django-elastic/0.0.1/
