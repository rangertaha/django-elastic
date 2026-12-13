import pytest


@pytest.fixture(autouse=True)
def _register_indexers():
    """Ensure the test indexers are registered before every test."""
    from tests.testapp import indexers  # noqa: F401


@pytest.fixture
def es_client():
    """The mocked Elasticsearch client wired into ``ArticleIndex``."""
    from tests.testapp.indexers import MOCK_ES

    MOCK_ES.reset_mock(return_value=True, side_effect=True)
    yield MOCK_ES
    MOCK_ES.reset_mock(return_value=True, side_effect=True)


class FakeBulk:
    """Stands in for ``elasticsearch.helpers.streaming_bulk``: records the
    actions and answers each with ``status[_id]`` (default 201 for an
    index, 200 for a delete)."""

    def __init__(self):
        self.actions = []
        self.calls = []
        self.status = {}

    def __call__(self, client, actions, chunk_size=500, **kwargs):
        self.calls.append({"client": client, "chunk_size": chunk_size, **kwargs})
        for action in actions:
            self.actions.append(action)
            op = action["_op_type"]
            status = self.status.get(action["_id"], 201 if op == "index" else 200)
            yield 200 <= status < 300, {op: {"_id": action["_id"], "status": status}}


@pytest.fixture
def bulk():
    from unittest import mock

    fake = FakeBulk()
    with (
        mock.patch("delastic.indexer.streaming_bulk", fake),
        # prune() scans the index; tests that need hits patch it again
        mock.patch("delastic.indexer.scan", return_value=iter(())),
    ):
        yield fake
