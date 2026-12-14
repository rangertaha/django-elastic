"""Indexers used by the test suite.

The Elasticsearch client is a MagicMock, so no test needs a cluster.
"""

from unittest import mock

from elasticsearch.dsl import Keyword, Text

from delastic.indexer import ModelIndex

from .models import Article, Typed

MOCK_ES = mock.MagicMock(name="mock-elasticsearch-client")


class ArticleIndex(ModelIndex):
    title = Text(analyzer="keyword")

    class Meta:
        model = Article
        client = MOCK_ES
        index = "test-articles"
        fields = ["title", "desc", "created"]
        exclude = ["url"]

    def clean_title(self):
        return (self.instance.title or "").strip()

    def indexable(self):
        return self.instance.active


class LabelledIndex(ModelIndex):
    label = Keyword()


class TypedIndex(LabelledIndex):
    hidden = Keyword()

    class Meta:
        model = Typed
        client = MOCK_ES
        index = "test-typed"
        exclude = ["skipped", "hidden"]

    def clean_label(self):
        return f"{self.instance.name}/{self.instance.slug}"
