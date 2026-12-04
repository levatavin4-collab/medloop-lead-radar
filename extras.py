"""Optional accelerators. The app works without them (stdlib fallback).

Researched on GitHub:
- adbar/trafilatura  -> main-text extraction from public pages (GPLv3).
- kurtmckee/feedparser -> robust RSS/Atom parsing (BSD-2).
- lexbor/selectolax  -> fast HTML parsing (MIT).
- lxml/lxml          -> XPath HTML parsing (BSD-3).
- natasha/natasha    -> Russian NER for organization names (MIT, heavy).
- pymorphy3          -> Russian morphology (MIT).
Install only if useful: ``pip install -r requirements-optional.txt``.
None are required; no paid API is used.
"""
import re


def available():
    result = {}
    for name in ('feedparser', 'trafilatura', 'selectolax', 'lxml', 'dateparser', 'natasha'):
        try:
            __import__(name)
            result[name] = True
        except Exception:
            result[name] = False
    return result


def _clean(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def html_meta(page):
    """Return (title, description) using lxml when present, else None."""
    try:
        from lxml import html as lh
        doc = lh.fromstring(page)
        title = _clean(doc.findtext('.//title'))
        desc = ''
        for node in doc.xpath('//meta'):
            if (node.get('name') or '').lower() == 'description':
                desc = _clean(node.get('content'))
                break
        return title, desc
    except Exception:
        return None


def feed_entries(body):
    """Parse RSS/Atom via feedparser if installed, else None (caller falls back)."""
    try:
        import feedparser
    except Exception:
        return None
    try:
        parsed = feedparser.parse(body)
        items = []
        for entry in parsed.entries:
            items.append({
                'title': _clean(entry.get('title')),
                'text': _clean(entry.get('summary') or entry.get('description')),
                'url': entry.get('link') or '',
                'published': entry.get('published') or entry.get('updated') or '',
            })
        return items or None
    except Exception:
        return None


def article_text(page, url=''):
    """Extract main article text via trafilatura if installed, else ''."""
    try:
        import trafilatura
        return trafilatura.extract(page, url=url, include_comments=False, include_tables=False) or ''
    except Exception:
        return ''
