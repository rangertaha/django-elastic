import pytest


@pytest.fixture
def es_client():
    """The mocked Elasticsearch client the test indexers use."""
    from tests.testapp.indexers import MOCK_ES

    MOCK_ES.reset_mock(return_value=True, side_effect=True)
    yield MOCK_ES
    MOCK_ES.reset_mock(return_value=True, side_effect=True)
