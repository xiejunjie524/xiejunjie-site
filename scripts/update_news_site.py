#!/usr/bin/env python3
"""Build the static newsroom from public feeds and publish checked Git updates."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.news_sources import (
    SOURCES, SOURCE_MAP, USER_AGENT, PublicHTML, canonical_url, categorize,
    collect_sources, excerpt, fetch_bytes, merge_articles, parse_date, plain_text,
    safe_url, select_current, utc_now,
)
from scripts.site_renderer import BEIJING, Newsroom, SITE_URL
from scripts.site_assets import public_route
from scripts.check_generated_site import validate_site
from scripts.news_translation import translate_current_articles


def sh(cmd, cwd=None, timeout=180):
    return subprocess.run(cmd, cwd=cwd, shell=False, encoding='utf-8', errors='replace',
                          capture_output=True, timeout=timeout)


class LegacyArticle(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.paragraphs = []
        self.links = []
        self.in_heading = False
        self.paragraph = None
        self.link = None
        self.structured_text = None
        self.structured = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script' and attrs.get('type') == 'application/ld+json':
            self.structured_text = []
        if tag == 'h1':
            self.in_heading = True
        if tag == 'p':
            self.paragraph = []
        if tag == 'a':
            self.link = [attrs.get('href', ''), []]

    def handle_data(self, data):
        if self.structured_text is not None:
            self.structured_text.append(data)
        if self.in_heading:
            self.title.append(data)
        if self.paragraph is not None:
            self.paragraph.append(data)
        if self.link is not None:
            self.link[1].append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.structured_text is not None:
            try:
                self.structured = json.loads(''.join(self.structured_text))
            except ValueError:
                pass
            self.structured_text = None
        if tag == 'h1':
            self.in_heading = False
        if tag == 'p' and self.paragraph is not None:
            self.paragraphs.append(''.join(self.paragraph))
            self.paragraph = None
        if tag == 'a' and self.link is not None:
            self.links.append((self.link[0], ''.join(self.link[1])))
            self.link = None


def import_legacy_articles(root, paths=None):
    imported = []
    for path in sorted(paths if paths is not None else (root / 'articles').glob('*.html')):
        parser = LegacyArticle()
        parser.feed(path.read_text(encoding='utf-8'))
        title = ''.join(parser.title).strip()
        if not title:
            continue
        metadata = next((value for value in parser.paragraphs if '原文标题：' in value), '')
        source = metadata.partition('来源：')[2].partition('。时间：')[0] or '历史来源'
        original = metadata.partition('原文标题：')[2].partition('。热度：')[0].strip('。')
        title = original or re.sub(r'^(科技前沿|开发者工具新趋势|AI 基础设施新动态|智能硬件观察|模型安全警报)：', '', title)
        original_time = metadata.partition('。时间：')[2].partition('。原文标题：')[0]
        published = parse_date(original_time or parser.structured.get('datePublished'))
        try:
            first_seen = datetime.strptime(path.stem[:8], '%Y%m%d').replace(tzinfo=BEIJING).astimezone(timezone.utc)
        except ValueError:
            first_seen = published or utc_now()
        url = safe_url(parser.structured.get('isBasedOn')) or next((safe_url(href) for href, text in parser.links if ('打开来源' in text or '阅读原文' in text) and safe_url(href)), '')
        if not url:
            url = next((safe_url(href) for href, _ in reversed(parser.links) if safe_url(href) and not href.startswith(SITE_URL)), '')
        url = url or SITE_URL + '/articles/' + path.name
        identity = hashlib.sha256(url.encode()).hexdigest()[:12]
        imported.append(dict(id=identity, title=plain_text(title), source=source, source_id='archive', kind='archive',
                             url=url, lang='zh' if re.search(r'[\u4e00-\u9fff]', title) else 'en',
                             category=categorize(title), summary='', slug=path.stem,
                             published_at=published.isoformat() if published else None,
                             first_seen=first_seen.isoformat(), image='', image_url='', legacy=True))
    return imported


def enrich_images(root, articles):
    try:
        from PIL import Image, ImageOps
    except ImportError as error:
        raise SystemExit('Install the image dependency: python -m pip install -r requirements.txt') from error
    images_dir = root / 'assets' / 'news'
    images_dir.mkdir(parents=True, exist_ok=True)
    Image.MAX_IMAGE_PIXELS = 40_000_000
    current = select_current(articles)
    candidates = list(dict.fromkeys(item['slug'] for item in current[:24] + [row for row in current if row['lang'] == 'zh'][:16]))
    by_slug = {item['slug']: item for item in articles}

    def enrich(slug):
        item = by_slug[slug]
        if item.get('image') and (root / item['image'].lstrip('/')).exists():
            return
        try:
            image_url = item.get('image_url', '')
            if not image_url or not item.get('summary'):
                try:
                    page, _ = fetch_bytes(item['url'], limit=3_000_000, timeout=10)
                    metadata = PublicHTML()
                    metadata.feed(page.decode('utf-8', errors='replace'))
                    image_url = image_url or safe_url(metadata.meta.get('og:image') or metadata.meta.get('twitter:image'), item['url'])
                    if not item.get('summary') and item['source_id'] != 'hackernews':
                        item['summary'] = excerpt(metadata.meta.get('og:description') or metadata.meta.get('description'), 150 if item['lang'] == 'zh' else 210)
                except Exception:
                    pass
            if not image_url:
                return
            raw, content_type = fetch_bytes(image_url, limit=5_000_000, timeout=12)
            if content_type not in ('image/jpeg', 'image/png', 'image/webp', 'image/avif', 'application/octet-stream'):
                return
            with Image.open(io.BytesIO(raw)) as original:
                if original.width < 320 or original.height < 160:
                    return
                image = ImageOps.exif_transpose(original).convert('RGB')
                image.thumbnail((960, 600), Image.Resampling.LANCZOS)
                file_name = hashlib.sha256(image_url.encode()).hexdigest()[:20] + '.webp'
                image.save(images_dir / file_name, 'WEBP', quality=78, method=5)
            item['image_url'] = image_url
            item['image'] = '/assets/news/' + file_name
        except Exception as error:
            print(f'image unavailable for {item["source_id"]}: {type(error).__name__}', file=sys.stderr)

    with ThreadPoolExecutor(max_workers=6) as executor:
        list(executor.map(enrich, candidates))


def prepare_responsive_images(root, articles):
    from PIL import Image
    variants_by_image = {}
    for item in articles:
        image_path = item.get('image', '')
        if not re.fullmatch(r'/assets/news/[a-z0-9-]+\.webp', image_path):
            continue
        path = root / image_path.lstrip('/')
        if not path.is_file():
            continue
        if image_path not in variants_by_image:
            variants = []
            with Image.open(path) as original:
                for width in (320, 640):
                    if original.width <= width:
                        continue
                    target = path.with_name(f'{path.stem}-{width}.webp')
                    if not target.exists():
                        resized = original.resize((width, max(1, round(original.height * width / original.width))), Image.Resampling.LANCZOS)
                        resized.save(target, 'WEBP', quality=76, method=5)
                    variants.append(dict(width=width, src='/assets/news/' + target.name))
                variants.append(dict(width=original.width, src=image_path))
            variants_by_image[image_path] = variants
        item['image_variants'] = variants_by_image[image_path]


def save_catalog(root, articles, statuses, built_at):
    data_dir = root / 'data'
    data_dir.mkdir(exist_ok=True)
    catalog = dict(version=2, built_at=built_at, articles=articles, sources=statuses)
    (data_dir / 'catalog.json').write_text(json.dumps(catalog, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    search = []
    for item in articles:
        search.append({key: item.get(key) for key in ('slug', 'title', 'title_zh', 'summary', 'summary_zh', 'source', 'source_id', 'category', 'published_at', 'first_seen', 'image', 'image_variants', 'legacy', 'lang')})
    (data_dir / 'search.json').write_text(json.dumps(search, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')


def publish_generated_files():
    if not (ROOT / '.git').exists():
        return False
    names = ['index.html', 'news.html', 'projects.html', 'sources.html', 'about.html', 'contact.html',
             'archive.html', 'saved.html', '404.html', 'api.html', 'rss.xml', 'feed.xml',
             'sitemap.xml', 'robots.txt', 'data', 'assets/news', 'assets/app', 'articles']
    generated_paths = [name for name in names if (ROOT / name).exists()]
    added = sh(['git', 'add', '--', *generated_paths], cwd=ROOT)
    if added.returncode:
        raise SystemExit(f'git add failed: {added.stderr.strip()[-500:]}')
    diff = sh(['git', 'diff', '--cached', '--quiet', '--', *generated_paths], cwd=ROOT)
    if diff.returncode == 0:
        print('generated files are unchanged; no commit or deploy needed')
        return False
    if diff.returncode != 1:
        raise SystemExit(f'git diff failed: {diff.stderr.strip()[-500:]}')
    message = f'feat: update tech news {utc_now():%Y-%m-%d %H:%M UTC}'
    committed = sh(['git', 'commit', '--only', '-m', message, '--', *generated_paths], cwd=ROOT)
    if committed.stdout.strip():
        print(committed.stdout.strip())
    if committed.returncode:
        raise SystemExit(f'git commit failed: {committed.stderr.strip()[-500:]}')
    pushed = sh(['git', 'push', 'origin', 'HEAD:main'], cwd=ROOT, timeout=120)
    if pushed.stdout.strip():
        print(pushed.stdout.strip())
    if pushed.returncode:
        raise SystemExit(f'git push failed: {pushed.stderr.strip()[-700:]}')
    print('generated files pushed to origin/main')
    if os.environ.get('CLOUDFLARE_API_TOKEN') and os.environ.get('CLOUDFLARE_ACCOUNT_ID'):
        deploy = sh(['npx.cmd' if os.name == 'nt' else 'npx', 'wrangler', 'pages', 'deploy', '.',
                     '--project-name', 'xiejunjie-site', '--branch', 'main', '--commit-dirty=true'], cwd=ROOT, timeout=300)
        if deploy.stdout.strip():
            print(deploy.stdout.strip())
        if deploy.returncode:
            raise SystemExit(f'Cloudflare Pages deploy failed: {deploy.stderr.strip()[-700:]}')
    else:
        print('Cloudflare Pages direct deploy credentials are not configured; relying on the connected Git deployment.')
    return True


def build_site(no_fetch=False, migrate=False, no_images=False):
    catalog_path = ROOT / 'data' / 'catalog.json'
    catalog = json.loads(catalog_path.read_text(encoding='utf-8')) if catalog_path.exists() else {}
    legacy = import_legacy_articles(ROOT) if not catalog else []
    existing = catalog.get('articles', legacy)
    if no_fetch:
        articles, statuses = existing, catalog.get('sources', [])
        built_at = catalog.get('built_at') or utc_now().isoformat()
    else:
        incoming, statuses = collect_sources(catalog.get('sources'))
        if sum(bool(status['ok']) for status in statuses) < 2:
            raise SystemExit('Fewer than two sources succeeded; preserving the existing published site.')
        articles = merge_articles(incoming, existing)
        built_at = utc_now().isoformat()
        if not no_images:
            enrich_images(ROOT, articles)
        translate_current_articles(select_current(articles))
    if not select_current(articles):
        raise SystemExit('No current feed articles available. Run a build without --no-fetch first.')
    for item in articles:
        source = SOURCE_MAP.get(item.get('source_id'), {})
        item['category'] = categorize(item['title'], source.get('category', item.get('category', 'technology')))
    prepare_responsive_images(ROOT, articles)
    save_catalog(ROOT, articles, statuses, built_at)
    renderer = Newsroom(ROOT, articles, statuses, built_at)
    if migrate:
        for item in legacy:
            renderer.render_article(item)
        slugs = {item['slug'] for item in articles}
        orphan_paths = [path for path in (ROOT / 'articles').glob('*.html') if path.stem not in slugs]
        by_url = {item['url']: item for item in articles}
        for item in import_legacy_articles(ROOT, orphan_paths):
            preferred = by_url.get(item['url'])
            if preferred:
                item = dict(preferred, slug=item['slug'], canonical_slug=preferred['slug'])
            renderer.render_article(item)
    renderer.build(migrate=migrate)
    print(f'built {len(renderer.current)} current stories; {len(articles)} archived records; '
          f'{sum(bool(row["ok"]) for row in statuses)}/{len(SOURCES)} sources available; '
          f'{sum(bool(row.get("image")) for row in renderer.current)} local news images')
    return articles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-publish', action='store_true', help='Build without committing or pushing')
    parser.add_argument('--no-fetch', action='store_true', help='Render the saved catalog without network requests')
    parser.add_argument('--no-images', action='store_true', help='Skip new image downloads')
    parser.add_argument('--migrate-legacy', action='store_true', help='Refresh historical article templates')
    args = parser.parse_args()
    build_site(no_fetch=args.no_fetch, migrate=args.migrate_legacy, no_images=args.no_images)
    print('site validation:', json.dumps(validate_site(ROOT), ensure_ascii=False))
    if not args.no_publish:
        publish_generated_files()


if __name__ == '__main__':
    main()
