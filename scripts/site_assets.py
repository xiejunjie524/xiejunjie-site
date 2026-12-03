"""Content-addressed assets and the public routes used by Cloudflare Pages."""
from __future__ import annotations

import base64
import hashlib
import html
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

SITE_HOST = 'xiejunjie.indevs.in'
THEME_BOOTSTRAP = 'try{document.documentElement.dataset.theme=localStorage.getItem("frontier-theme")==="dark"?"dark":"light"}catch(e){document.documentElement.dataset.theme="light"}'
THEME_CSP_HASH = 'sha256-' + base64.b64encode(hashlib.sha256(THEME_BOOTSTRAP.encode()).digest()).decode()


def public_route(value):
    parts = urlsplit(value)
    if parts.netloc and parts.netloc != SITE_HOST:
        return value
    path = parts.path
    if not path.startswith('/'):
        return value
    if path.endswith('/index.html'):
        path = path[:-10] or '/'
    elif path.endswith('.html'):
        path = path[:-5]
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


class PublicRoutes(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts = []

    def start(self, tag, attrs, close):
        output = []
        for key, value in attrs:
            if value is None:
                output.append(key)
            else:
                if key in ('href', 'action', 'data-copy'):
                    value = public_route(value)
                output.append(f'{key}="{html.escape(value, quote=True)}"')
        self.parts.append('<' + tag + (' ' + ' '.join(output) if output else '') + close)

    def handle_starttag(self, tag, attrs):
        self.start(tag, attrs, '>')

    def handle_startendtag(self, tag, attrs):
        self.start(tag, attrs, '/>')

    def handle_endtag(self, tag):
        self.parts.append(f'</{tag}>')

    def handle_data(self, value):
        self.parts.append(value)

    def handle_entityref(self, name):
        self.parts.append(f'&{name};')

    def handle_charref(self, name):
        self.parts.append(f'&#{name};')

    def handle_comment(self, data):
        self.parts.append(f'<!--{data}-->')

    def handle_decl(self, decl):
        self.parts.append(f'<!{decl}>')


def clean_document(document):
    parser = PublicRoutes()
    parser.feed(document)
    parser.close()
    return ''.join(parser.parts)


def bundle_assets(root):
    root = Path(root)
    css = root / 'styles.css'
    javascript = root / 'site.js'
    search = root / 'search-core.js'
    if not all(path.exists() for path in (css, javascript, search)):
        return dict(css='/styles.css', js='/site.js')
    directory = root / 'assets' / 'app'
    directory.mkdir(parents=True, exist_ok=True)
    result = {}
    for extension, text in [('css', css.read_text(encoding='utf-8')),
                            ('js', search.read_text(encoding='utf-8') + '\n;\n' + javascript.read_text(encoding='utf-8'))]:
        raw = text.encode('utf-8')
        digest = hashlib.sha256(raw).hexdigest()[:16]
        filename = f'site.{digest}.{extension}'
        target = directory / filename
        if not target.exists():
            target.write_bytes(raw)
        result[extension] = '/assets/app/' + filename
    return result


def resolve_public_file(root, value):
    root = Path(root)
    relative = urlsplit(value).path.lstrip('/')
    target = root / (relative or 'index.html')
    if target.is_file():
        return target
    if not target.suffix:
        html_file = target.with_suffix('.html')
        if html_file.is_file():
            return html_file
    if target.is_dir() and (target / 'index.html').is_file():
        return target / 'index.html'
    return target
