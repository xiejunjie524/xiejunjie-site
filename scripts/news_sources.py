"""Public feed ingestion and normalized, attributed news metadata."""
from __future__ import annotations

import gzip
import hashlib
import html
import ipaddress
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

UTC = timezone.utc
USER_AGENT = 'FrontierTechObserver/2.0 (+https://xiejunjie.indevs.in/about.html)'
CATEGORIES = {
    'automotive': ('汽车与出行', 'CarFront', '新车、电动车、电池、智能驾驶与出行技术'),
    'digital': ('数码与消费', 'Smartphone', '手机、电脑、影像、游戏与消费电子'),
    'research': ('大模型与研究', 'FlaskConical', '模型进展、研究论文与开放生态'),
    'products': ('AI 产品', 'Sparkles', '应用发布、产品迭代与日常体验'),
    'developers': ('开发者工具', 'Code2', '编程助手、开源项目与 Agent'),
    'hardware': ('智能硬件', 'Cpu', '芯片、机器人与端侧智能'),
    'industry': ('产业与政策', 'Globe2', '商业动态、治理与技术的社会影响'),
    'technology': ('科技前沿', 'Orbit', '科学发现、航天、能源与互联网技术'),
}
SOURCES = [
    dict(id='qbitai', name='量子位', feed='https://www.qbitai.com/feed', url='https://www.qbitai.com/', kind='media', lang='zh', category='products', description='人工智能、智能汽车、研究与科技产业报道。'),
    dict(id='ithome', name='IT之家', feed='https://www.ithome.com/rss/', url='https://www.ithome.com/', kind='media', lang='zh', category='technology', feed_limit=30, current_limit=18, description='手机、电脑、汽车、AI 与综合科技资讯。'),
    dict(id='sspai', name='少数派', feed='https://sspai.com/feed', url='https://sspai.com/', kind='media', lang='zh', category='digital', current_limit=10, description='消费电子、软件应用、数字生活与产品体验。'),
    dict(id='ifanr', name='爱范儿', feed='https://www.ifanr.com/feed', url='https://www.ifanr.com/', kind='media', lang='zh', category='digital', feed_limit=20, current_limit=12, description='数码产品、智能汽车、AI 应用与消费科技。'),
    dict(id='geekpark', name='极客公园', feed='https://www.geekpark.net/rss', url='https://www.geekpark.net/', kind='media', lang='zh', category='technology', feed_limit=20, current_limit=10, description='前沿科技、创业公司、产品与技术商业观察。'),
    dict(id='cnbeta', name='cnBeta', feed='https://www.cnbeta.com.tw/backend.php', url='https://www.cnbeta.com.tw/', kind='media', lang='zh', category='technology', feed_limit=30, current_limit=14, filter_tech=True, description='科学、数码、汽车、计算机与互联网科技动态。'),
    dict(id='openai', name='OpenAI', feed='https://openai.com/news/rss.xml', url='https://openai.com/news/', kind='official', lang='en', category='research', description='OpenAI 的研究、产品与公司公告。'),
    dict(id='deepmind', name='Google DeepMind', feed='https://deepmind.google/blog/rss.xml', url='https://deepmind.google/blog/', kind='official', lang='en', category='research', description='Google DeepMind 研究团队的一手进展。'),
    dict(id='google', name='Google AI', feed='https://blog.google/technology/ai/rss/', url='https://blog.google/technology/ai/', kind='official', lang='en', category='products', description='Google AI 产品、应用和技术更新。'),
    dict(id='huggingface', name='Hugging Face', feed='https://huggingface.co/blog/feed.xml', url='https://huggingface.co/blog', kind='official', lang='en', category='research', description='开源模型、数据集与机器学习工程实践。'),
    dict(id='nvidia', name='NVIDIA', feed='https://blogs.nvidia.com/feed/', url='https://blogs.nvidia.com/', kind='official', lang='en', category='hardware', description='GPU、机器人、物理 AI 与计算基础设施。'),
    dict(id='mit', name='MIT News', feed='https://news.mit.edu/rss/topic/artificial-intelligence2', url='https://news.mit.edu/topic/artificial-intelligence2', kind='research', lang='en', category='research', description='麻省理工学院的 AI 研究与科学报道。'),
    dict(id='github', name='GitHub Blog', feed='https://github.blog/ai-and-ml/feed/', url='https://github.blog/ai-and-ml/', kind='official', lang='en', category='developers', description='AI 编程、Copilot 与开发者工作流。'),
    dict(id='techcrunch', name='TechCrunch', feed='https://techcrunch.com/category/artificial-intelligence/feed/', url='https://techcrunch.com/category/artificial-intelligence/', kind='media', lang='en', category='industry', description='AI 公司、产品、融资与产业报道。'),
    dict(id='verge', name='The Verge', feed='https://www.theverge.com/rss/ai-artificial-intelligence/index.xml', url='https://www.theverge.com/ai-artificial-intelligence', kind='media', lang='en', category='products', description='人工智能产品、平台与科技文化报道。'),
    dict(id='hackernews', name='Hacker News', feed='https://hnrss.org/newest?q=AI&points=20', url='https://news.ycombinator.com/', kind='community', lang='en', category='developers', description='达到 20 分的 AI 相关社区讨论，单独标注为社区来源。'),
]
SOURCE_MAP = {source['id']: source for source in SOURCES}
KIND_LABELS = {'official': '官方发布', 'media': '媒体报道', 'research': '研究机构', 'community': '社区讨论', 'archive': '历史收录'}


def utc_now():
    return datetime.now(UTC)


def parse_date(value):
    if not value:
        return None
    try:
        result = parsedate_to_datetime(str(value))
    except (TypeError, ValueError, IndexError, OverflowError):
        try:
            result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except (TypeError, ValueError):
            return None
    return (result.replace(tzinfo=UTC) if result.tzinfo is None else result).astimezone(UTC)


def iso_date(value):
    parsed = parse_date(value)
    return parsed.isoformat() if parsed else None


def safe_url(value, base=''):
    value = urljoin(base, html.unescape(str(value or '').strip()))
    try:
        parts = urlsplit(value)
        if parts.scheme not in ('https', 'http') or not parts.hostname or parts.username or parts.password:
            return ''
        hostname = parts.hostname.lower()
        if hostname == 'localhost' or hostname.endswith(('.local', '.internal')):
            return ''
        try:
            if not ipaddress.ip_address(hostname).is_global:
                return ''
        except ValueError:
            pass
        return value
    except ValueError:
        return ''


def canonical_url(value):
    value = safe_url(value)
    if not value:
        return ''
    parts = urlsplit(value)
    query = [(key, val) for key, val in parse_qsl(parts.query, keep_blank_values=True)
             if not key.lower().startswith('utm_') and key.lower() not in ('fbclid', 'gclid', 'ref_src')]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip('/') or '/', urlencode(query), ''))


class PublicHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.images = []
        self.meta = {}
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('script', 'style', 'noscript'):
            self.ignored += 1
        if tag in ('p', 'div', 'br', 'li', 'h1', 'h2', 'h3'):
            self.parts.append(' ')
        if tag == 'img':
            image = attrs.get('data-src') or attrs.get('src', '')
            if image:
                self.images.append(image)
        if tag == 'meta':
            key = attrs.get('property') or attrs.get('name')
            if key:
                self.meta[key.lower()] = attrs.get('content', '')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript'):
            self.ignored = max(0, self.ignored - 1)
        if tag in ('p', 'div', 'li'):
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)

    @property
    def text(self):
        return re.sub(r'\s+', ' ', ''.join(self.parts)).strip()


def plain_text(value):
    parser = PublicHTML()
    parser.feed(str(value or ''))
    return parser.text


def excerpt(value, limit=190):
    text = plain_text(value)
    if re.fullmatch(r'A [Bb]log post by .+ on Hugging Face\.?', text):
        return ''
    for marker in ('The post ', 'Comments URL:', 'Article URL:'):
        text = text.split(marker, 1)[0].strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(' ', 1)[0].rstrip(' ,;:，；：') + '…' if ' ' in text[:limit] else text[:limit].rstrip('，；：') + '…'


def categorize(title, default='products'):
    value = title.lower()
    rules = [
        ('automotive', r'汽车|新车|车企|车机|车载|车型|电动车|皮卡|轿车|纯电|智驾|自动驾驶|辅助驾驶|无人驾驶|充电桩|动力电池|固态电池|增程|混动|小鹏|比亚迪|蔚来|理想汽车|零跑|极氪|小米汽车|魏牌|特斯拉|丰田|大众汽车|宝马|奔驰|\bsuv\b|\bmpv\b|\bpickup\b|\btesla\b|\bev\b|\bevs\b|electric (?:car|vehicle)|self.driving|autonomous (?:car|driving)|\bautomotive\b|\bwaymo\b|\brivian\b|\bbyd\b'),
        ('digital', r'手机|平板|笔记本|台式机|相机|镜头|耳机|手表|手环|戒指|头显|显示器|电视|家电|游戏|主机|掌机|数码|影像|折叠屏|路由器|键盘|鼠标|充电宝|\biphone\b|\bipad\b|\bmacbook\b|\bimac\b|\bsmartphone|\bcamera\b|\bheadphone|\bearbud|\blaptop|\bwearable|\bplaystation\b|\bxbox\b|\bnintendo\b|\bpixel \d|\bgalaxy (?:s|z|watch)|\boura\b|\bvision pro\b'),
        ('industry', r'policy|regulat|copyright|funding|acqui|lawsuit|senate|congress|valuation|workforce|safety|privacy|encrypt|cryptograph|融资|估值|收购|监管|版权|裁员|安全|政策|密码|加密|隐私'),
        ('hardware', r'\bgpu\b|\bcpu\b|\bchip|robot|humanoid|\bcuda\b|\bjetson\b|hardware|on.device|\bblackwell\b|\bddr\d|\bdram\b|\bhbm\d?|\bssd\b|\bdrone|芯片|机器人|硬件|算力|英伟达|端侧|具身|半导体|处理器|内存|硬盘|无人机'),
        ('developers', r'\bagent|coding|copilot|developer|github|\bcode\b|sdk|\brag\b|antigravity|编程|开发|代码|智能体|工作流|自动化'),
        ('research', r'\bmodel|\bllm|benchmark|research|\bpaper|dataset|training|reinforcement|gemma|模型|论文|研究|训练|推理|开源|多模态|强化学习'),
        ('products', r'\bai\b|人工智能|openai|anthropic|chatgpt|claude|gemini|deepseek|\bgrok\b|豆包|通义|千问|智谱'),
        ('technology', r'航天|卫星|火箭|太空|量子|核聚变|新能源|太阳能|科学|通信|互联网|\bspace\b|\bquantum\b|\bfusion\b|\benergy\b|\bsatellite\b'),
    ]
    for category, pattern in rules:
        if re.search(pattern, value, flags=re.I):
            return category
    return default if default in CATEGORIES else 'products'


def is_ai_related(title):
    return bool(re.search(r'\bai\b|人工智能|大模型|机器人|智能体|生成式|深度学习|机器学习|英伟达|算力|芯片|claude|gemini|chatgpt|openai|deepseek|copilot|\bagent\b|通义|千问|智谱|豆包|月之暗面', title, re.I))


def is_tech_related(title):
    return is_ai_related(title) or categorize(title, 'technology') != 'technology' or bool(re.search(
        r'科技|科学|航天|卫星|火箭|太空|量子|核聚变|新能源|太阳能|通信|互联网|软件|操作系统|浏览器|处理器|内存|硬盘|电池|网络|微软|苹果|谷歌|华为|小米|三星|\bwindows\b|\blinux\b|\bandroid\b|\bios\b|\bddr\d|\bintel\b|\bamd\b|\bscience\b|\bspace\b|\benergy\b|\bquantum\b',
        title, re.I))


def fetch_bytes(url, limit=6_000_000, timeout=18):
    if not safe_url(url):
        raise ValueError('Invalid public URL')
    request = Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/html, */*', 'Accept-Encoding': 'gzip'})
    with urlopen(request, timeout=timeout) as response:
        data = response.read(limit + 1)
        content_type = response.headers.get_content_type()
    if len(data) > limit:
        raise ValueError('Response exceeds size limit')
    if data[:2] == b'\x1f\x8b':
        data = gzip.decompress(data)
        if len(data) > limit:
            raise ValueError('Expanded response exceeds size limit')
    return data, content_type


def local_name(tag):
    return tag.rsplit('}', 1)[-1]


def parse_feed(raw, source, now=None):
    now = now or utc_now()
    root = ET.fromstring(raw)
    nodes = [node for node in root.iter() if local_name(node.tag) in ('item', 'entry')]
    result = []
    for node in nodes[:100]:
        fields = {}
        images = []
        link = ''
        for child in node:
            key = local_name(child.tag)
            text = ''.join(child.itertext()).strip()
            if key == 'link':
                if child.attrib.get('rel', 'alternate') == 'alternate':
                    link = child.attrib.get('href') or text or link
            elif key in ('thumbnail', 'enclosure') or (key == 'content' and child.attrib.get('url')):
                if child.attrib.get('type', 'image/').startswith('image/') or child.attrib.get('medium') == 'image':
                    images.append(child.attrib.get('url', ''))
            else:
                fields.setdefault(key, text)
        title = plain_text(fields.get('title', ''))
        url = canonical_url(link)
        if (not title or not url or (source.get('filter_ai') and not is_ai_related(title))
                or (source.get('filter_tech') and not is_tech_related(title))):
            continue
        published = parse_date(fields.get('pubDate') or fields.get('published') or fields.get('updated') or fields.get('date'))
        if published and published > now + timedelta(minutes=5):
            continue
        raw_summary = fields.get('description') or fields.get('summary') or fields.get('encoded') or fields.get('content') or ''
        parser = PublicHTML()
        parser.feed(raw_summary)
        images.extend(parser.images)
        image_url = next((safe_url(image, url) for image in images if safe_url(image, url)), '')
        summary = '' if source['id'] == 'hackernews' else excerpt(raw_summary, 150 if source['lang'] == 'zh' else 210)
        identity = hashlib.sha256(url.encode()).hexdigest()[:12]
        title_slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:44].rstrip('-') or source['id']
        date_slug = (published or now).strftime('%Y%m%d')
        result.append(dict(id=identity, title=title, url=url, source=source['name'], source_id=source['id'],
                           kind=source['kind'], lang=source['lang'], category=categorize(title, source['category']),
                           summary=summary, published_at=published.isoformat() if published else None,
                           first_seen=now.isoformat(), slug=f'{date_slug}-{title_slug}-{identity[:7]}',
                           image_url=image_url, image='', legacy=False))
        if len(result) >= source.get('feed_limit', 10):
            break
    return result


def collect_sources(previous_status=None):
    previous_status = {item['id']: item for item in (previous_status or [])}
    articles, statuses = [], []
    checked_at = utc_now().isoformat()

    def collect(source):
        failure = ''
        for attempt in range(2):
            try:
                raw, _ = fetch_bytes(source['feed'])
                items = parse_feed(raw, source)
                if not items:
                    raise ValueError('No eligible articles in this feed')
                return items, dict(id=source['id'], ok=True, checked_at=checked_at, last_success=checked_at, count=len(items))
            except Exception as error:
                failure = type(error).__name__
        old = previous_status.get(source['id'], {})
        return [], dict(id=source['id'], ok=False, checked_at=checked_at, last_success=old.get('last_success'), count=0, error=failure)

    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(collect, source): source for source in SOURCES}
        for future in as_completed(futures):
            items, status = future.result()
            articles.extend(items)
            statuses.append(status)
    statuses.sort(key=lambda item: next(index for index, source in enumerate(SOURCES) if source['id'] == item['id']))
    return articles, statuses


def merge_articles(incoming, existing):
    existing_by_url = {canonical_url(item['url']): item for item in existing if item.get('url')}
    merged = {}
    titles = set()
    priority = {'official': 0, 'research': 1, 'media': 2, 'community': 3, 'archive': 4}
    for item in sorted(incoming, key=lambda row: priority.get(row.get('kind'), 4)):
        url = canonical_url(item.get('url'))
        if not url:
            continue
        title_key = re.sub(r'\W+', '', unicodedata.normalize('NFKC', item['title']).casefold())
        if url in merged or title_key in titles:
            continue
        old = existing_by_url.get(url, {})
        item = dict(item)
        item['slug'] = old.get('slug') or item['slug']
        item['first_seen'] = old.get('first_seen') or item['first_seen']
        item['image'] = old.get('image') or item.get('image', '')
        for translated_field, source_field, original_field in (
            ('title_zh', 'title_zh_for', 'title'),
            ('summary_zh', 'summary_zh_for', 'summary'),
        ):
            if (old.get(translated_field)
                    and old.get(source_field, old.get(original_field)) == item.get(original_field)):
                item[translated_field] = old[translated_field]
                item[source_field] = item.get(original_field, '')
                if old.get(translated_field + '_revision'):
                    item[translated_field + '_revision'] = old[translated_field + '_revision']
        if old.get('translation_revision'):
            item['translation_revision'] = old['translation_revision']
        if (old.get('title') == item.get('title') and old.get('summary') == item.get('summary')
                and old.get('translation_attempted_at')):
            item['translation_attempted_at'] = old['translation_attempted_at']
            if old.get('translation_attempted_revision'):
                item['translation_attempted_revision'] = old['translation_attempted_revision']
        merged[url] = item
        titles.add(title_key)
    for item in existing:
        url = canonical_url(item.get('url')) or 'archive:' + item['slug']
        title_key = re.sub(r'\W+', '', unicodedata.normalize('NFKC', item['title']).casefold())
        if url not in merged and title_key not in titles:
            merged[url] = item
            titles.add(title_key)
    return sorted(merged.values(), key=article_time, reverse=True)[:1600]


def article_time(item):
    return parse_date(item.get('published_at') or item.get('first_seen')) or datetime(2000, 1, 1, tzinfo=UTC)


def select_current(articles, limit=96):
    current = []
    counts = {}
    for item in sorted(articles, key=article_time, reverse=True):
        if item.get('legacy') or item.get('source_id') not in SOURCE_MAP:
            continue
        source = item['source_id']
        if counts.get(source, 0) >= SOURCE_MAP[source].get('current_limit', 6):
            continue
        current.append(item)
        counts[source] = counts.get(source, 0) + 1
        if len(current) >= limit:
            break
    return current
