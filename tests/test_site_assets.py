import fnmatch
import tempfile
import unittest
from pathlib import Path

from scripts.site_assets import THEME_BOOTSTRAP, THEME_CSP_HASH, bundle_assets, clean_document, public_route, resolve_public_file


class PublicRouteTests(unittest.TestCase):
    def test_internal_routes_preserve_query_and_fragment(self):
        self.assertEqual(public_route('/news.html?q=AI#results'), '/news?q=AI#results')
        self.assertEqual(public_route('/index.html'), '/')
        self.assertEqual(public_route('/articles/example.html'), '/articles/example')

    def test_external_article_addresses_remain_unchanged(self):
        external = 'https://example.com/report.html?x=1'
        self.assertEqual(public_route(external), external)

    def test_own_absolute_addresses_use_public_routes(self):
        self.assertEqual(public_route('https://xiejunjie.indevs.in/about.html#editorial'), 'https://xiejunjie.indevs.in/about#editorial')

    def test_html_pass_preserves_entities_and_unsafe_text(self):
        source = '<!doctype html><p>&lt;script&gt; &amp; &#39;</p><a href="/news.html?q=a&amp;b=c">News</a>'
        result = clean_document(source)
        self.assertIn('&lt;script&gt; &amp; &#39;', result)
        self.assertIn('href="/news?q=a&amp;b=c"', result)
        self.assertNotIn('<script>', result)

    def test_bootstrap_is_not_changed_by_html_serialization(self):
        source = '<script>' + THEME_BOOTSTRAP + '</script>'
        self.assertEqual(clean_document(source), source)
        headers = (Path(__file__).resolve().parents[1] / '_headers').read_text(encoding='utf-8')
        self.assertIn("'" + THEME_CSP_HASH + "'", headers)

    def test_only_site_owned_copy_links_are_rewritten(self):
        source = '<button data-copy="https://xiejunjie.indevs.in/news.html">Copy</button><a href="https://source.example/news.html">Original</a>'
        result = clean_document(source)
        self.assertIn('data-copy="https://xiejunjie.indevs.in/news"', result)
        self.assertIn('href="https://source.example/news.html"', result)


class AssetBundleTests(unittest.TestCase):
    def test_hashed_assets_have_one_unambiguous_immutable_cache_policy(self):
        headers = (Path(__file__).resolve().parents[1] / '_headers').read_text(encoding='utf-8')
        for route in (
            '/assets/app/site.bdca893463eb95a0.css',
            '/assets/app/site.29eda45dbedcfaf9.js',
            '/assets/news/ee98f5c7ddd760a40c36.webp',
        ):
            directives = []
            matches = False
            for line in headers.splitlines():
                if not line.strip():
                    continue
                if not line.startswith(' '):
                    matches = fnmatch.fnmatch(route, line.strip())
                elif matches and ':' in line:
                    key, value = line.strip().split(':', 1)
                    if key.lower() == 'cache-control':
                        directives.append(value.strip())
            self.assertEqual(directives, ['public, max-age=31536000, immutable'], route)

    def test_bundles_are_stable_and_change_when_content_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'styles.css').write_text('body { color: black; }', encoding='utf-8')
            (root / 'search-core.js').write_text('var Search = {};', encoding='utf-8')
            (root / 'site.js').write_text('var App = {};', encoding='utf-8')
            before = bundle_assets(root)
            self.assertEqual(before, bundle_assets(root))
            (root / 'site.js').write_text('var App = {newFeature: true};', encoding='utf-8')
            after = bundle_assets(root)
            self.assertEqual(before['css'], after['css'])
            self.assertNotEqual(before['js'], after['js'])
            self.assertTrue((root / before['js'].lstrip('/')).exists())
            self.assertTrue((root / after['js'].lstrip('/')).exists())

    def test_clean_paths_resolve_to_preserved_html_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'news.html').write_text('news', encoding='utf-8')
            self.assertEqual(resolve_public_file(root, '/news?q=x'), root / 'news.html')


if __name__ == '__main__':
    unittest.main()
