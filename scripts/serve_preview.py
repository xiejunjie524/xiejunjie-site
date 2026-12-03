"""Preview the public clean URLs and response headers on localhost."""
from __future__ import annotations

import argparse
import fnmatch
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.site_assets import public_route, resolve_public_file


class PreviewHandler(SimpleHTTPRequestHandler):
    def translate_path(self, value):
        path = unquote(urlsplit(value).path)
        target = resolve_public_file(self.directory, path).resolve()
        if not target.is_relative_to(Path(self.directory).resolve()):
            return str(Path(self.directory) / '__outside_root__')
        return str(target)

    def send_head(self):
        parsed = urlsplit(self.path)
        original = Path(self.directory) / unquote(parsed.path).lstrip('/')
        if parsed.path.endswith('.html') and original.is_file():
            self.send_response(301)
            self.send_header('Location', public_route(self.path))
            self.end_headers()
            return None
        return super().send_head()

    def end_headers(self):
        file = Path(self.directory) / '_headers'
        policy = {}
        matches = False
        if file.exists():
            for line in file.read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                if not line.startswith(' '):
                    matches = fnmatch.fnmatch(urlsplit(self.path).path, line.strip())
                elif matches and ':' in line:
                    key, value = line.strip().split(':', 1)
                    policy[key] = value.strip()
        for key, value in policy.items():
            self.send_header(key, value)
        super().end_headers()

    def send_error(self, code, message=None, explain=None):
        page = Path(self.directory) / '404.html'
        if code == 404 and page.exists():
            body = page.read_bytes()
            self.send_response(404)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)
            return
        super().send_error(code, message, explain)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8876)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), partial(PreviewHandler, directory=str(ROOT)))
    print(f'Preview: http://127.0.0.1:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
