from django.dispatch import receiver
from django.utils.html import strip_tags
from elasticsearch.dsl import Keyword, Text

from delastic.indexer import ModelIndex
from delastic.signals import pre_index

from .models import Article


class ArticleIndex(ModelIndex):
    title = Text(analyzer="english", fields={"raw": Keyword()})
    desc = Text(analyzer="english")

    class Meta:
        model = Article
        # client = Elasticsearch()
        # index = 'news'
        # doc_type = 'article'
        fields = ["title", "desc", "created", "url"]
        exclude = ["image"]

    def clean_title(self):
        return self.instance.title

    def clean_desc(self):
        # Feed descriptions are HTML; index the text, not the markup
        return strip_tags(self.instance.desc or "")

    def indexable(self):
        return self.instance.active


@receiver(pre_index)
def pre_index_handler(sender, instance, **kwargs):
    """Signal intercept before indexing"""
    # print('Django Instance: ', instance)
