"""Template helpers for search results."""

from django import template

register = template.Library()


@register.filter
def hit_fields(hit):
    """A hit's fields as ``(name, value)`` pairs.

    ``hit.to_dict.items`` doesn't work in a template: Django tries a key
    lookup first, so a document with an ``items`` field breaks it.
    """
    return list(hit.to_dict().items())
