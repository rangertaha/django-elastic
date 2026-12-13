from delastic.views import SearchView

from .indexers import ArticleIndex


class NewsSearch(SearchView):
    indexer = ArticleIndex
    search_fields = ["title^2", "desc"]
    paginate_by = 10
    template_name = "simpleapp/article_list.html"
