"""Shared Persian company-name search for the public directory and v2.1 discovery.

Equivalent Arabic/Persian Yeh and Kaf and optional spaces/ZWNJ should match.
The query remains bounded and uses parameterized ORM expressions (no raw SQL).
"""
import unicodedata
from django.db.models import F, Value
from django.db.models.functions import Replace


_REPLACEMENTS = (
    ('ي', 'ی'),
    ('ى', 'ی'),
    ('ك', 'ک'),
    ('آ', 'ا'),
    ('أ', 'ا'),
    ('إ', 'ا'),
    ('\u200c', ''),
    ('\u200f', ''),
    ('\u00a0', ''),
    (' ', ''),
    ('\t', ''),
)


def normalized_name_search(value):
    """Normalize typed lookup text only; never change persisted company names."""
    if not isinstance(value, str):
        return ''
    normalized = unicodedata.normalize('NFKC', value.strip()[:100])
    for old, new in _REPLACEMENTS:
        normalized = normalized.replace(old, new)
    return normalized


def search_companies(queryset, text):
    """Search a normalized computed name while keeping original spelling intact."""
    query = normalized_name_search(text)
    if not query:
        return queryset
    expression = F('display_name')
    for old, new in _REPLACEMENTS:
        expression = Replace(expression, Value(old), Value(new))
    return queryset.annotate(_v210_search_name=expression).filter(
        _v210_search_name__icontains=query
    )
