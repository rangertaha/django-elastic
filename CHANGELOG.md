# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-13

### Changed

- The signal receivers are no longer re-exported from the `delastic` package.
  Import them from `delastic.tasks` if you need them.
- `delete()` only ignores a missing document. Connection and other errors from
  Elasticsearch now raise instead of being silently dropped.
- Integer, boolean, float and decimal model fields, and subclasses of the
  mapped fields like `SlugField` and `URLField`, are now mapped and indexed.
  Limit them with `Meta.fields` or `Meta.exclude`.
- Packaging moved to hatchling, with a committed `uv.lock`. Django 5.2.20 and
  elasticsearch 9.6 are the new minimum versions.

### Added

- Indexer modules named `indexer.py` or `indexers.py` in installed apps are
  imported on startup.
- `create_elastic_mapping` creates the index and mapping for every indexer.
- `delastic.__version__`.
- Docs site built with Sphinx and Furo.
- CodeQL, Dependabot, pip-audit and a docs build in CI.

### Fixed

- `Meta.fields` and `Meta.exclude` were ignored.
- Fields declared on an indexer were dropped unless the model had a field of
  the same name.
- `import delastic` needed configured Django settings.
- `create_elastic_index` failed for models without an `objects` manager, and
  loaded every row into memory.
- A string in `DJANGO_ELASTIC["hosts"]` was split into characters, and
  `host:port` got a second port added.
- The example template rendered feed HTML unescaped.

## [0.1.0] - 2026-12-13

### Added

- Test suite with pytest and pytest-django. Elasticsearch is mocked, so it
  runs without a cluster.
- CI with ruff, mypy and the tests on Python 3.12, 3.13 and 3.14.
- Publishing to PyPI with trusted publishing on version tags.

### Changed

- Python 3.12+ and Django 5.2. Python 2 and Django 1.9 code was ported.
- elasticsearch 9.x with the bundled `elasticsearch.dsl` instead of the
  separate `elasticsearch-dsl` package, without mapping types.
- Hosts in `DJANGO_ELASTIC` are turned into node URLs, with a new `scheme`
  setting.
- Timestamps are timezone aware.
- Moved the package to a `src/` layout and from `setup.py` to `pyproject.toml`.

### Fixed

- The package metadata said BSD-3-Clause while `LICENSE` is MIT.

### Removed

- Unused imports and dead code in the example app.

## [0.0.1] - 2016-08-03

### Added

- `ModelIndex` to map Django models to Elasticsearch documents, with
  `clean_<field>` methods and an `indexable()` hook.
- Indexing on `post_save` and removal on `post_delete`.
- `pre_index`, `post_index`, `pre_delete` and `post_delete` signals.
- `create_elastic_index` and `create_elastic_mapping` commands.
- `DJANGO_ELASTIC` settings for hosts, port and index.
- Example project in `example/`.

[Unreleased]: https://github.com/rangertaha/django-elastic/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/rangertaha/django-elastic/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/rangertaha/django-elastic/releases/tag/v0.1.0
[0.0.1]: https://pypi.org/project/django-elastic/0.0.1/
