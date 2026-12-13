"""Fetch RSS feeds and store their entries as ``Article`` rows."""

import os
from urllib.parse import urlsplit

import feedparser
from dateutil import parser as tparser
from django.core.management.base import BaseCommand
from django.utils import timezone
from simpleapp.models import Article

FEEDS = os.path.join(os.path.abspath(os.path.dirname(__file__)), "urls.txt")


def parse_date(value):
    """Feed dates may or may not carry a zone; USE_TZ needs aware ones."""
    parsed = tparser.parse(value)
    return parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed)


class Command(BaseCommand):
    help = "Retrieve rss article feeds"

    def handle(self, *args, **options):
        with open(FEEDS) as f:
            urls = f.readlines()
            for url in urls:
                url = url.strip()
                self.get_feed_entries(url)

    def get_feed_entries(self, url):
        parse = feedparser.parse(url)
        num = len(parse.entries)
        if num > 0:
            for entry in parse.entries:
                title = getattr(entry, "title", None)
                url = getattr(entry, "link", None)
                if url and urlsplit(url).scheme not in ("http", "https"):
                    url = None  # e.g. javascript: from an untrusted feed
                desc = getattr(entry, "description", None)
                if not desc:
                    desc = getattr(entry, "summary", None)

                item, created = Article.objects.get_or_create(
                    title=title, url=url, desc=desc
                )

                pubdate = getattr(entry, "published", None)
                if pubdate:
                    item.created = parse_date(pubdate)

                udate = getattr(entry, "updated", None)
                if udate:
                    item.updated = parse_date(udate)
                item.save()
                print(item.title)
