from django.views.generic import ListView

from .models import Article


class NewsSearch(ListView):
    model = Article
    paginate_by = 10
