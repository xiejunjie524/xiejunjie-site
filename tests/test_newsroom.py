import copy
import json
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts import news_sources as feeds
from scripts import update_news_site as updater
from scripts.site_renderer import Newsroom, diverse_stories, lead_story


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

    def test_general_tech_source_includes_cameras_and_cars(self):
        camera = RSS.replace(b'A new coding agent', b'A new mirrorless camera')
        car = RSS.replace(b'A new coding agent', '魏牌三车齐发，纯电旗舰开启预订'.encode())
        self.assertEqual(feeds.parse_feed(camera, feeds.SOURCE_MAP['ithome'], NOW)[0]['category'], 'digital')
        self.assertEqual(feeds.parse_feed(car, feeds.SOURCE_MAP['ithome'], NOW)[0]['category'], 'automotive')
        self.assertEqual(len(feeds.parse_feed(RSS, feeds.SOURCE_MAP['ithome'], NOW)), 1)

    def test_tech_filter_keeps_science_and_rejects_non_tech_news(self):
        science = RSS.replace(b'A new coding agent', '核聚变能源取得突破'.encode())
        unrelated = RSS.replace(b'A new coding agent', b'Local election results and celebrity gossip')
        self.assertEqual(feeds.parse_feed(science, feeds.SOURCE_MAP['cnbeta'], NOW)[0]['category'], 'technology')
        self.assertEqual(feeds.parse_feed(unrelated, feeds.SOURCE_MAP['cnbeta'], NOW), [])

    def test_topic_classification_distinguishes_devices_cars_and_ai(self):
        examples = {
            '特斯拉推出新的自动驾驶模型': 'automotive',
            'iPhone 新机搭载 AI 影像芯片': 'digital',
            'Oura Ring 5 smart wearable review': 'digital',
            'NVIDIA GPU accelerates inference': 'hardware',
            '美光送样单条 64GB DDR5-8000 内存': 'hardware',
            '江西五十铃 M7 皮卡预售': 'automotive',
            '新款 SUV 智能驾驶系统发布': 'automotive',
            '我国攻击无人机家族再上新': 'hardware',
            'OpenAI 与 Anthropic 呼吁升级密码体系': 'industry',
            'OpenAI and Anthropic introduce new services': 'products',
            'New language model research': 'research',
            'AI coding agent SDK release': 'developers',
            '卫星互联网与量子通信新进展': 'technology',
        }
        for title, category in examples.items():
            with self.subTest(title=title):
                self.assertEqual(feeds.categorize(title, 'technology'), category)

    def test_general_sources_collect_more_than_ten_stories(self):
        root = ET.fromstring(RSS)
        channel = root.find('channel')
        for index in range(20):
            item = copy.deepcopy(channel[0])
            item.find('title').text = f'Smartphone release {index}'
            item.find('link').text = f'https://example.com/{index}'
            channel.append(item)
        self.assertEqual(len(feeds.parse_feed(ET.tostring(root), feeds.SOURCE_MAP['ithome'], NOW)), 21)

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

    def test_refresh_preserves_matching_translations_and_invalidates_source_changes(self):
        old = sample()
        old.update(title_zh='新的编程智能体', title_zh_for=old['title'],
                   summary_zh='来源提供的摘要。', summary_zh_for=old['summary'],
                   translation_attempted_at=NOW.isoformat(), translation_attempted_revision=3,
                   title_zh_revision=3, summary_zh_revision=1)
        same = feeds.merge_articles([sample()], [old])[0]
        self.assertEqual(same['title_zh'], old['title_zh'])
        self.assertEqual(same['summary_zh'], old['summary_zh'])
        self.assertEqual(same['title_zh_revision'], 3)
        self.assertEqual(same['summary_zh_revision'], 1)
        self.assertEqual(same['translation_attempted_revision'], 3)
        changed_title = feeds.merge_articles([sample(title='A corrected coding agent')], [old])[0]
        self.assertNotIn('title_zh', changed_title)
        self.assertNotIn('title_zh_revision', changed_title)
        self.assertEqual(changed_title['summary_zh'], old['summary_zh'])
        self.assertNotIn('translation_attempted_at', changed_title)
        changed_summary = feeds.merge_articles([dict(sample(), summary='A corrected excerpt.')], [old])[0]
        self.assertEqual(changed_summary['title_zh'], old['title_zh'])
        self.assertNotIn('summary_zh', changed_summary)
        self.assertNotIn('summary_zh_revision', changed_summary)
        self.assertNotIn('translation_attempted_at', changed_summary)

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

    def test_different_homepage_sections_skip_the_same_event(self):
        lead = sample('verge', title='Sanders Declares a National Emergency on AI')
        repeated = sample('techcrunch', title="Bernie Sanders declares AI a 'national emergency' and calls upon Congress")
        different = sample('mit', title='Researchers Build a New Robotics Benchmark')
        self.assertEqual(diverse_stories([repeated, different], 3, excluded=[lead]), [different])

    def test_old_illustrated_story_does_not_displace_todays_news(self):
        old = dict(sample(), published_at='2026-11-01T00:00:00+00:00', image='/old.webp', lang='zh')
        fresh = sample('mit', title='A current science update')
        self.assertIs(lead_story([old, fresh], NOW.isoformat()), fresh)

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

    def test_translation_reaches_list_article_search_metadata_and_rss(self):
        self.item.update(title_zh='新的模型研究', summary_zh='来源的中文摘要。')
        self.renderer.build()
        updater.save_catalog(self.root, [self.item], [], NOW.isoformat())
        card = self.renderer.story_card(self.item)
        self.assertIn('>新的模型研究</span>', card)
        self.assertIn('来源的中文摘要。', card)
        self.assertIn('data-lang="en"', card)
        self.assertIn('data-original-title=', card)
        article = (self.root / 'articles' / (self.item['slug'] + '.html')).read_text(encoding='utf-8')
        self.assertIn('<h1>新的模型研究</h1>', article)
        self.assertIn('机器翻译 · 英文原题', article)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', article)
        self.assertIn('A genuine source excerpt.', article)
        metadata = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', article).group(1))
        self.assertEqual(metadata['headline'], self.item['title_zh'])
        self.assertEqual(metadata['alternateName'], self.item['title'])
        self.assertEqual(metadata['inLanguage'], 'zh-CN')
        index = json.loads((self.root / 'data' / 'search.json').read_text(encoding='utf-8'))[0]
        self.assertEqual(index['title_zh'], self.item['title_zh'])
        self.assertEqual(index['title'], self.item['title'])
        rss = ET.parse(self.root / 'rss.xml').find('./channel/item')
        self.assertEqual(rss.findtext('title'), self.item['title_zh'])
        self.assertIn(self.item['title'], rss.findtext('description'))
        self.assertEqual(rss.findtext('pubDate'), 'Thu, 03 Dec 2026 04:00:00 +0000')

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

    def test_homepage_sections_do_not_repeat_articles(self):
        items = []
        for index in range(30):
            source = ['openai', 'mit', 'github', 'ithome', 'qbitai'][index % 5]
            item = sample(source, title=f'Story{index} technology{index}')
            items.append(dict(item, slug=f'unique-{index}'))
        Newsroom(self.root, items, [], NOW.isoformat()).render_home()
        text = (self.root / 'index.html').read_text(encoding='utf-8')
        slugs = re.findall(r'data-slug="([^"]+)"', text)
        self.assertGreater(len(slugs), 15)
        self.assertEqual(len(slugs), len(set(slugs)))

    def test_original_link_appears_before_large_article_image(self):
        self.item['image'] = '/assets/news/example.webp'
        self.renderer.render_article(self.item)
        text = (self.root / 'articles' / (self.item['slug'] + '.html')).read_text(encoding='utf-8')
        self.assertLess(text.index('original-link'), text.index('article-figure'))

    def test_new_topics_are_available_in_navigation_and_filters(self):
        self.renderer.build()
        text = (self.root / 'news.html').read_text(encoding='utf-8')
        for category in ['automotive', 'digital', 'technology']:
            self.assertIn(f'data-filter="{category}"', text)
            self.assertIn(f'/news?category={category}', text)

    def test_responsive_images_have_real_smaller_files_and_correct_widths(self):
        from PIL import Image
        directory = self.root / 'assets' / 'news'
        directory.mkdir(parents=True)
        Image.new('RGB', (960, 600), '#336699').save(directory / 'example.webp')
        self.item['image'] = '/assets/news/example.webp'
        updater.prepare_responsive_images(self.root, [self.item])
        self.assertEqual([row['width'] for row in self.item['image_variants']], [320, 640, 960])
        for variant in self.item['image_variants']:
            with Image.open(self.root / variant['src'].lstrip('/')) as image:
                self.assertEqual(image.width, variant['width'])
        markup = self.renderer.image(self.item, variant='compact')
        self.assertIn('example-320.webp 320w', markup)
        self.assertIn('sizes="82px"', markup)


if __name__ == '__main__':
    unittest.main()
