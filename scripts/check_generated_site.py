"""Validate generated navigation, assets, metadata, feeds, and discovery files."""
from __future__ import annotations

import json
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET


class PageLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []
        self.h1 = 0
        self.modern = False
        self.redirect = False
        self.canonical = False
        self.description = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'h1':
            self.h1 += 1
        if tag == 'meta':
            if attrs.get('name') == 'site-version':
                self.modern = attrs.get('content') == '2'
            if attrs.get('name') == 'description':
                self.description = bool(attrs.get('content'))
            if attrs.get('http-equiv', '').lower() == 'refresh':
                self.redirect = True
                target = attrs.get('content', '').partition('url=')[2]
                if target.startswith('/'):
                    self.paths.append(urlsplit(target).path)
        if tag == 'link' and attrs.get('rel') == 'canonical':
            self.canonical = bool(attrs.get('href'))
        for key in ('href', 'src'):
            value = attrs.get(key, '')
            if value.startswith('/') and not value.startswith('//'):
                self.paths.append(urlsplit(value).path)


def validate_site(root):
    root = Path(root)
    errors = []
    files = list(root.glob('*.html')) + list((root / 'articles').glob('*.html'))
    references = set()
    redirects = 0
    for file in files:
        parsed = PageLinks()
        parsed.feed(file.read_text(encoding='utf-8'))
        if parsed.redirect:
            redirects += 1
        elif parsed.h1 != 1 or not parsed.modern or not parsed.canonical or not parsed.description:
            errors.append(f'Invalid heading or metadata: {file.relative_to(root)}')
        references.update(parsed.paths)
    for path in sorted(references):
        target = root / (unquote(path).lstrip('/') or 'index.html')
        if not target.exists():
            errors.append(f'Missing linked file: {path}')
    if (root / 'rss.xml').read_bytes() != (root / 'feed.xml').read_bytes():
        errors.append('RSS aliases contain different content')
    feed = ET.parse(root / 'rss.xml')
    count = len(feed.findall('./channel/item'))
    if not count:
        errors.append('RSS has no items')
    for item in feed.findall('./channel/item'):
        if not item.findtext('pubDate') or not item.findtext('guid'):
            errors.append('RSS item is missing date or GUID')
    sitemap = ET.parse(root / 'sitemap.xml')
    for node in sitemap.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc'):
        path = unquote(urlsplit(node.text).path).lstrip('/') or 'index.html'
        if not (root / path).exists():
            errors.append(f'Sitemap points to missing file: {path}')
    catalog = json.loads((root / 'data' / 'catalog.json').read_text(encoding='utf-8'))
    search = json.loads((root / 'data' / 'search.json').read_text(encoding='utf-8'))
    if len(search) != len(catalog['articles']):
        errors.append('Search index differs from the article catalog')
    for item in search:
        if not (root / 'articles' / (item['slug'] + '.html')).exists():
            errors.append(f'Search result missing: {item["slug"]}')
    if errors:
        raise ValueError('\n'.join(errors[:30]))
    return dict(html_pages=len(files), preserved_redirects=redirects, local_references=len(references),
                rss_items=count, searchable_articles=len(search), missing_links=0)


if __name__ == '__main__':
    print(json.dumps(validate_site(Path(__file__).resolve().parents[1]), ensure_ascii=False))
