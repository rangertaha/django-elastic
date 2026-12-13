# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- The `delastic.W001` check warns when a reverse foreign key's `add()` /
  `set()` wouldn't be reindexed because the model's base manager isn't an
  `IndexedManager`.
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
  `?q=` multi-match query, `filter_fields` filters, `ordering`, and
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

- CI and publish workflows use `actions/checkout` v7, `actions/setup-python`
  v7, `actions/upload-artifact` v7 and `actions/download-artifact` v8
  (Node.js 24). The test, lint and docs dependency groups now require
  pytest 9.2, pytest-django 4.14, pytest-cov 7.1, hypothesis 6.170, ruff
  0.17, mypy 2.4 and Sphinx 9.2; the build needs setuptools 80.
- The `pre_index` / `post_index` / `pre_delete` / `post_delete` signals are
  sent with the indexer *class* as `sender`, so a receiver can listen to one
  indexer, and the indexer instance as `indexer`.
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

- `IndexedQuerySet.update()` and `bulk_update()` ignored `.using()` and
  wrote to the router's database.
- With multi-table inheritance, a child indexer whose `clean_id` used a
  child-only field made every delete of a parent or child row fail and roll
  back. Delete signals now only reach the indexers the deleted object
  belongs to, and a failing `clean_id` is logged instead of aborting the
  delete.
- `QuerySet.update()` that changed the primary key left the old document
  in the index and never indexed the new pk.
- A base manager that filters (`Meta.base_manager_name` on a soft-delete
  manager) kept soft-deleted rows in the index and made `update()` on
  hidden rows a no-op.
- `SearchView` filters are now lenient `match` queries, so Elasticsearch
  parses each value with the field's own type and date `format`: a value it
  can't parse (`2024-02-30`, `nan`, a date in the wrong format) matches
  nothing instead of failing the search, and a valid value in any custom
  date format matches. `?q=` is lenient too, so `search_fields` may include
  number and date fields.
- `ordering` as a string sorted on each character, and `get_ordering()` was
  ignored.
- `IndexedQuerySet.update()` rewrote the statement (pks read first, then
  updated in batches), which lost the queryset's filter and annotations,
  updated a row twice when a to-many filter repeated it, re-ran the filter
  between batches, and could exceed the database's parameter limit (a
  large `bulk_update()` on SQLite failed). It now runs Django's `update()`
  unchanged and reindexes the rows matching just before or after it.
- A delete no longer skips every indexer's document when one indexer's
  `clean_id` fails; only that indexer's is skipped, and logged.
- A primary-key change through `update()` on an indexer that overrides
  `clean_id` logs that the old documents were left in the index.
- Deleting a multi-table child with `delete(keep_parents=True)` removed the
  kept parent row's documents too.
- A `SearchView` query with more words than the cluster's clause limit
  returned a server error; it is now a 400.
- Composite primary keys (Django 5.2) broke `update()`, `bulk_create()`,
  `create_elastic_index` and pruning. Their document id is now the JSON list
  of the key's values.
- `IndexedQuerySet.update()` kept the queryset's cached rows, and with no
  matching rows didn't check its arguments, unlike `QuerySet.update()`.
- `class Meta(ParentIndex.Meta)`, as documented, raised `AttributeError`.
- A URL host without a port (`http://es1`) ignored the `port` setting and
  failed to connect; an `https` URL keeps 443 unless `port` is set. Hosts
  with credentials but no scheme (`user:pass@es1`) work too.
- `create_elastic_index` with an unknown model label exited successfully;
  it is now an error.
- An unpaginated `SearchView` (`paginate_by = None`) listed only 10 hits;
  it now lists up to `max_results`.
- `cloud_id` in `DJANGO_ELASTIC["options"]` failed, since `hosts` was
  always passed too.
- A `DecimalField` primary key got different document ids from single and
  bulk updates (`"1.50"` and `"1.5"`), leaving a stale duplicate. Ids that
  aren't ints or strings are now sent as strings.
- `update()` setting a one-to-one primary key to a model instance didn't
  index the row under its new pk.
- `create_elastic_index --batch-size 0` crashed; it is now a usage error.
- Example app: feed links that aren't `http(s)` (`javascript:`) are dropped
  on import.
- Deleting through an instance whose pk wasn't in the database's form
  (`Decimal("1.5")` for a stored `1.50`, a UUID as a hex string) left the
  document in the index. Default document ids are now normalised.
- The `post_delete` receiver listened to every model, which turned off
  Django's fast deletes project-wide. It is now connected only for indexed
  models and their proxies.
- A write to an index that didn't exist yet let Elasticsearch create it
  with a guessed mapping, which `create_elastic_mapping` then couldn't
  change. The index is now created with its mapping first.
- An empty string primary key made Elasticsearch invent a random document
  id on each save. Such rows are now reported instead of indexed.
- `Meta.fields = "__all__"` mapped no fields; it now means every field.
- Composite primary keys given with parts in another form (`("1", "x")` for
  an integer part) left documents behind on delete, and `sync_rows()` could
  delete the document of a row that exists. Each part is now converted by
  its field.
- `DateTimeField` primary keys got a different document id when the
  instance held a time zone other than UTC.
- `SearchView` returned a server error when the index didn't exist yet; it
  now shows no results.
- `update()` changing part of a composite primary key left the old
  document and never indexed the new key.
- A naive `DateTimeField` primary key got a different document id when a
  time zone other than `TIME_ZONE` was active.
- `sync_row()` didn't accept a composite key's document id (`hit.meta.id`).
- Hosts given as `es1/prefix`, with surrounding spaces, or with
  `"port": None` built URLs the client couldn't use.
- `delastic.W001` warned about foreign keys with `related_name="+"`, which
  have no reverse `add()`/`set()`.
- `sync_rows()` (and so `bulk_create()`) indexed and then deleted a row
  whose pk it was given in another form, such as a naive datetime.
- `SearchView` page counts ignored a `post_filter` or `min_score` added in
  `get_search()`, so it showed empty pages.
- `sync_row()`, `sync_rows()` and `prune()` without `using` read from the
  router's read database; a lagging replica made `prune()` delete the
  documents of new rows. They now read from the write database.
- The publish workflow didn't run `ruff format --check`.
- Integer fields were mapped to 32-bit `integer`, so valid larger values
  (a `PositiveIntegerField` on MySQL, any `IntegerField` on SQLite) failed
  to index. They are now `long`, and `PositiveBigIntegerField` is
  `unsigned_long`.
- `prune()` kept duplicate documents stored under another spelling of a
  live row's id (`"1.50"` next to `"1.5"`).
- An unsaved instance got the document id `"None"`; it is now reported.
- With multi-table inheritance from two parents, the second parent's index
  was synced under the child's pk, so the wrong row was reindexed. Each
  indexer now gets its own model's pk.
- `create_elastic_index` read rows from the router's read database, so a
  lagging replica could overwrite fresh documents. It now reads the write
  database; `--database` picks another.
- Documents removed by id (pruning, a primary-key change) sent no
  `pre_delete`/`post_delete`; they now do, with `instance=None`.
- One row whose `clean_<field>` raised stopped a whole bulk run; it is now
  reported as an error and the rest are indexed.
- The publish workflow pins `pypa/gh-action-pypi-publish` to a release.

- A model's own non-date `timestamp` field was filled with the indexing time
  when null, so those rows failed to index.
- `create_elastic_index App.Model` didn't find models whose app label has
  capitals.

- `sync_rows()` given pks as strings (`hit.meta.id`, form data) deleted the
  documents of rows that exist.
- Saving an object, then saving it again as a new row in the same
  transaction (`obj.pk = None; obj.save()`), indexed only the second row.
- Documents Elasticsearch rejected during an `IndexedManager` reindex were
  dropped without a log entry; they're now logged.
- Overriding `clean_id` also wrote the custom id into the model's `id`
  field, which failed for string ids.
- Saving a multi-table parent row didn't update the child model's indexer.
- `bulk_create(ignore_conflicts=True)` silently left the new rows
  unindexed; it now logs a warning.
- `IndexedQuerySet.update()` read the matching pks separately from the
  update (possibly on a read replica), so a row could be updated without
  being reindexed. The reads and the update now run in one transaction on
  the write database.
- Two `create_elastic_mapping` runs at once (parallel deploys) could fail
  with "index already exists".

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
- The README and example declared titles with `analyzer='keyword'`, which
  keeps a title as one term, so the example's search box only found titles
  typed in full. They now use the `english` analyzer with an exact
  `title.raw` subfield; the example also indexes descriptions without
  their HTML, and keeps its SQLite file next to `settings.py` whatever the
  working directory.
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
