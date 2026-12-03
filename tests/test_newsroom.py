import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts import news_sources as feeds
from scripts import update_news_site as updater
from scripts.site_renderer import Newsroom, diverse_stories


NOW = datetime(2026, 12, 3, 6, 0, tzinfo=timezone.utc)
RSS = b'''<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
<item><title>A new coding agent</title><link>https://example.com/story?utm_source=test</link>
<pubDate>Thu, 03 Dec 2026 04:00:00 +0000</pubDate>
<description>&lt;p&gt;A genuine source excerpt.&lt;/p&gt;&lt;script&gt;bad()&lt;/script&gt;</description>
<media:thumbnail url="https://example.com/image.jpg"/></item></channel></rss>'''
ATOM = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<title>New model research</title><link rel="self" href="https://example.com/feed/one"/>
<link rel="alternate" href="https://example.com/one"/><published>2026-12-03T03:00:00Z</published>
<summary type="html">An original research summary.</summary></entry></feed>'''


def sample(source='openai', title='A new coding agent', url='https://example.com/story'):
    config = copy.deepcopy(feeds.SOURCE_MAP[source])
    item = feeds.parse_feed(RSS, config, NOW)[0]
    item['title'], item['url'] = title, url
    return item


class FeedParsingTests(unittest.TestCase):
    def test_rss_keeps_source_date_excerpt_and_media(self):
        item = feeds.parse_feed(RSS, feeds.SOURCE_MAP['openai'], NOW)[0]
        self.assertEqual(item['url'], 'https://example.com/story')
        self.assertEqual(item['published_at'], '2026-12-03T04:00:00+00:00')
        self.assertEqual(item['summary'], 'A genuine source excerpt.')
        self.assertEqual(item['image_url'], 'https://example.com/image.jpg')
        self.assertEqual(item['category'], 'developers')

    def test_atom_uses_alternate_link_and_namespace(self):
        item = feeds.parse_feed(ATOM, feeds.SOURCE_MAP['verge'], NOW)[0]
        self.assertEqual(item['url'], 'https://example.com/one')
        self.assertEqual(item['published_at'], '2026-12-03T03:00:00+00:00')
        self.assertEqual(item['summary'], 'An original research summary.')

    def test_missing_publication_date_is_not_invented(self):
        raw = RSS.replace(b'<pubDate>Thu, 03 Dec 2026 04:00:00 +0000</pubDate>', b'')
        item = feeds.parse_feed(raw, feeds.SOURCE_MAP['openai'], NOW)[0]
        self.assertIsNone(item['published_at'])
        self.assertEqual(item['first_seen'], NOW.isoformat())

    def test_future_articles_are_not_published(self):
        raw = RSS.replace(b'03 Dec 2026 04:00', b'04 Dec 2026 04:00')
        self.assertEqual(feeds.parse_feed(raw, feeds.SOURCE_MAP['openai'], NOW), [])

    def test_general_tech_source_filters_unrelated_items(self):
        unrelated = RSS.replace(b'A new coding agent', b'A new mirrorless camera')
        self.assertEqual(feeds.parse_feed(unrelated, feeds.SOURCE_MAP['ithome'], NOW), [])
        self.assertEqual(len(feeds.parse_feed(RSS, feeds.SOURCE_MAP['ithome'], NOW)), 1)

    def test_untrusted_markup_and_urls_are_rejected(self):
        self.assertEqual(feeds.plain_text('<p>Useful</p><style>evil</style><script>evil</script>'), 'Useful')
        for value in ['javascript:alert(1)', 'file:///etc/passwd', 'http://localhost/x', 'http://127.0.0.1/x', 'http://169.254.169.254/']:
            self.assertEqual(feeds.safe_url(value), '')

    def test_community_feed_does_not_republish_comments_metadata(self):
        item = feeds.parse_feed(RSS, feeds.SOURCE_MAP['hackernews'], NOW)[0]
        self.assertEqual(item['summary'], '')
        self.assertEqual(item['kind'], 'community')

    def test_generic_author_bylines_are_not_presented_as_summaries(self):
        self.assertEqual(feeds.excerpt('A Blog post by Example on Hugging Face'), '')

    def test_chinese_titles_receive_unique_stable_slugs(self):
        first = RSS.replace(b'A new coding agent', '开源模型发布'.encode())
        second = first.replace(b'example.com/story', b'example.com/other')
        a = feeds.parse_feed(first, feeds.SOURCE_MAP['qbitai'], NOW)[0]
        b = feeds.parse_feed(second, feeds.SOURCE_MAP['qbitai'], NOW)[0]
        self.assertNotEqual(a['slug'], b['slug'])
        self.assertEqual(a['slug'], feeds.parse_feed(first, feeds.SOURCE_MAP['qbitai'], NOW)[0]['slug'])


class CatalogTests(unittest.TestCase):
    def test_temporary_feed_failure_is_retried(self):
        with patch.object(feeds, 'SOURCES', [feeds.SOURCE_MAP['openai']]), patch.object(
            feeds, 'fetch_bytes', side_effect=[TimeoutError(), (RSS, 'application/rss+xml')]
        ) as fetch:
            items, statuses = feeds.collect_sources()
        self.assertTrue(statuses[0]['ok'])
        self.assertEqual(len(items), 1)
        self.assertEqual(fetch.call_count, 2)

    def test_failed_source_keeps_last_success_time(self):
        previous = [dict(id='openai', last_success='2026-12-01T00:00:00+00:00')]
        with patch.object(feeds, 'SOURCES', [feeds.SOURCE_MAP['openai']]), patch.object(
            feeds, 'fetch_bytes', side_effect=TimeoutError()
        ):
            items, statuses = feeds.collect_sources(previous)
        self.assertFalse(statuses[0]['ok'])
        self.assertEqual(statuses[0]['last_success'], previous[0]['last_success'])
        self.assertEqual(items, [])

    def test_official_source_wins_over_community_duplicate(self):
        official = sample('openai')
        community = sample('hackernews')
        merged = feeds.merge_articles([community, official], [])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]['source_id'], 'openai')

    def test_refresh_preserves_slug_first_seen_and_image(self):
        old = sample()
        old.update(slug='permanent-old-link', first_seen='2026-12-01T00:00:00+00:00', image='/assets/news/a.webp')
        incoming = sample()
        merged = feeds.merge_articles([incoming], [old])[0]
        for key in ('slug', 'first_seen', 'image'):
            self.assertEqual(merged[key], old[key])

    def test_identical_titles_are_deduplicated_across_urls(self):
        one = sample()
        other = sample('hackernews', url='https://other.example.com/a')
        self.assertEqual(len(feeds.merge_articles([one], [other])), 1)

    def test_one_source_cannot_dominate_selection(self):
        items = [dict(sample(), slug=f'item-{index}') for index in range(12)]
        items.append(sample('mit', title='Different research', url='https://example.com/research'))
        current = feeds.select_current(items)
        self.assertEqual(sum(item['source_id'] == 'openai' for item in current), 6)
        self.assertEqual(len(current), 7)
        self.assertEqual(len(diverse_stories(items, 2)), 2)
        self.assertEqual(diverse_stories(items, 2)[1]['source_id'], 'mit')

    def test_homepage_briefs_skip_reworded_coverage_of_the_same_story(self):
        first = sample('verge', title='Sanders Declares a National Emergency on AI')
        distinct = sample('mit', title='Researchers Build a New Robotics Benchmark')
        repeated = sample(
            'techcrunch',
            title="Bernie Sanders declares AI a 'national emergency' and calls upon Congress",
        )
        selected = diverse_stories([first, distinct, repeated], 5)
        self.assertEqual([item['title'] for item in selected], [first['title'], distinct['title']])

    def test_total_source_failure_leaves_published_files_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'articles').mkdir()
            (root / 'index.html').write_text('existing site', encoding='utf-8')
            statuses = [dict(id=source['id'], ok=False) for source in feeds.SOURCES]
            with patch.object(updater, 'ROOT', root), patch.object(updater, 'collect_sources', return_value=([], statuses)):
                with self.assertRaisesRegex(SystemExit, 'preserving the existing published site'):
                    updater.build_site()
            self.assertEqual((root / 'index.html').read_text(), 'existing site')
            self.assertFalse((root / 'data').exists())


class RenderingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.item = sample(title='A model <script>alert(1)</script> & research')
        self.renderer = Newsroom(self.root, [self.item], [], NOW.isoformat())

    def tearDown(self):
        self.temp.cleanup()

    def test_all_pages_share_metadata_navigation_and_safe_content(self):
        self.renderer.build()
        for filename in ['index.html', 'news.html', 'projects.html', 'sources.html', 'about.html', 'contact.html', 'saved.html', 'archive.html', '404.html']:
            text = (self.root / filename).read_text(encoding='utf-8')
            self.assertIn('name="description"', text)
            self.assertIn('rel="canonical"', text)
            self.assertIn('id="main-nav"', text)
            self.assertEqual(text.count('<h1'), 1, filename)
            self.assertNotIn('<script>alert(1)</script>', text)
        article = (self.root / 'articles' / (self.item['slug'] + '.html')).read_text(encoding='utf-8')
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', article)
        self.assertIn('原始发布时间', article)
        self.assertNotIn('短期看，它更像一个趋势信号', article)

    def test_rss_uses_original_date_and_stable_guid(self):
        self.renderer.build()
        rss = ET.parse(self.root / 'rss.xml')
        entry = rss.find('./channel/item')
        self.assertEqual(entry.findtext('pubDate'), 'Thu, 03 Dec 2026 04:00:00 +0000')
        self.assertTrue(entry.findtext('guid').endswith(self.item['slug'] + '.html'))
        self.assertEqual((self.root / 'rss.xml').read_bytes(), (self.root / 'feed.xml').read_bytes())

    def test_no_source_date_is_labelled_as_collection_time(self):
        self.item['published_at'] = None
        self.renderer.render_article(self.item)
        article = (self.root / 'articles' / (self.item['slug'] + '.html')).read_text(encoding='utf-8')
        self.assertIn('本站收录时间', article)
        self.assertNotIn('datePublished', article)

    def test_sitemap_contains_published_articles(self):
        self.renderer.build()
        sitemap = ET.parse(self.root / 'sitemap.xml')
        locations = sitemap.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc')
        self.assertTrue(any(node.text.endswith('/articles/' + self.item['slug']) for node in locations))

    def test_missing_legacy_source_does_not_link_back_to_itself(self):
        self.item.update(legacy=True, url='https://xiejunjie.indevs.in/articles/' + self.item['slug'] + '.html')
        self.renderer.render_article(self.item)
        text = (self.root / 'articles' / (self.item['slug'] + '.html')).read_text(encoding='utf-8')
        self.assertIn('原始来源链接缺失', text)
        self.assertNotIn('original-link', text)


if __name__ == '__main__':
    unittest.main()
