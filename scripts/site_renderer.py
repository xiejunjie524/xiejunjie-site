"""Shared static newsroom pages. All feed text is escaped at the boundary."""
from __future__ import annotations

import html
import hashlib
import json
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
from email.utils import format_datetime

from scripts.news_sources import CATEGORIES, SOURCES, SOURCE_MAP, KIND_LABELS, article_time, parse_date, select_current
from scripts.site_assets import THEME_BOOTSTRAP, bundle_assets, clean_document, public_route

SITE_TITLE = '前沿科技观察'
SITE_URL = 'https://xiejunjie.indevs.in'
BEIJING = timezone(timedelta(hours=8))


def esc(value):
    return html.escape(str(value or ''), quote=True)


def icon(name, extra=''):
    return f'<svg class="icon {extra}" width="20" height="20" aria-hidden="true"><use href="/assets/icons.svg#{esc(name)}"></use></svg>'


def date_label(value, short=False):
    parsed = parse_date(value)
    if not parsed:
        return '时间未提供'
    return parsed.astimezone(BEIJING).strftime('%m-%d %H:%M' if short else '%Y-%m-%d %H:%M')


def article_link(item):
    return '/articles/' + item['slug'] + '.html'


HEADLINE_STOPWORDS = {
    'a', 'an', 'and', 'are', 'as', 'at', 'be', 'before', 'by', 'for', 'from',
    'how', 'in', 'into', 'is', 'of', 'on', 'or', 'the', 'their', 'to', 'with',
    'ai', 'artificial', 'intelligence', 'new', 'says', 'said',
}


def headline_terms(title):
    normalized = unicodedata.normalize('NFKC', title).casefold()
    terms = set(re.findall(r'[a-z0-9]{3,}', normalized)) - HEADLINE_STOPWORDS
    for run in re.findall(r'[\u3400-\u9fff]+', normalized):
        terms.update(run[index:index + 3] for index in range(len(run) - 2))
    return terms


def headlines_overlap(first, second):
    first_terms = headline_terms(first)
    second_terms = headline_terms(second)
    if not first_terms or not second_terms:
        return False
    shared = len(first_terms & second_terms)
    return shared >= 3 and shared / min(len(first_terms), len(second_terms)) >= 0.75


def is_repeated_headline(item, selected):
    return any(headlines_overlap(item['title'], row['title']) for row in selected)


def diverse_stories(items, limit, excluded=()):
    selected, seen = [], set()
    for item in items:
        if item in excluded or is_repeated_headline(item, excluded):
            continue
        if item['source_id'] not in seen and not is_repeated_headline(item, selected):
            selected.append(item)
            seen.add(item['source_id'])
        if len(selected) == limit:
            return selected
    for item in items:
        if item not in selected and item not in excluded and not is_repeated_headline(item, list(excluded) + selected):
            selected.append(item)
            if len(selected) == limit:
                break
    return selected


def lead_story(items, built_at):
    now = parse_date(built_at)
    recent = [item for item in items if now - article_time(item) <= timedelta(hours=24)] or items
    def score(item):
        substance = bool(re.search(r'发布|推出|上线|开源|量产|交付|获批|launch|release|introduc|available', item['title'], re.I))
        return (3 * (item.get('lang') == 'zh') + 2 * bool(item.get('summary'))
                + 2 * bool(item.get('image')) + 2 * substance
                + (item.get('kind') in ('official', 'research')), article_time(item))
    return max(recent, key=score)


class Newsroom:
    def __init__(self, root, articles, statuses, built_at):
        self.root = Path(root)
        self.articles = articles
        self.current = select_current(articles)
        self.statuses = {row['id']: row for row in statuses}
        self.built_at = built_at
        self.counts = Counter(row['category'] for row in self.current)
        self.assets = bundle_assets(self.root)
        search_file = self.root / 'data' / 'search.json'
        self.index_version = hashlib.sha256(search_file.read_bytes()).hexdigest()[:12] if search_file.exists() else 'preview'

    def time(self, item):
        value = item.get('published_at') or item.get('first_seen')
        prefix = '' if item.get('published_at') else '收录 '
        return f'<time datetime="{esc(value)}">{prefix}{date_label(value, True)}</time>'

    def source_meta(self, item, category=True):
        label = CATEGORIES.get(item['category'], CATEGORIES['products'])[0]
        language_hint = '英文来源 · 中文为机器翻译' if item.get('title_zh') else '英文来源'
        language = f'<span class="language" title="{language_hint}">EN</span>' if item.get('lang') == 'en' else ''
        category_html = f'<span class="category-label">{label}</span>' if category else ''
        return f'<div class="story-meta">{category_html}<span>{esc(item["source"])}</span>{language}{self.time(item)}</div>'

    def save_button(self, item):
        return f'<button class="icon-button bookmark-button" type="button" data-save="{esc(item.get("canonical_slug") or item["slug"])}" aria-label="收藏这条资讯" aria-pressed="false" title="稍后读">{icon("bookmark")}</button>'

    def image(self, item, lead=False, variant='row'):
        if not item.get('image'):
            return ''
        loading = 'fetchpriority="high" loading="eager"' if lead else 'loading="lazy" decoding="async"'
        responsive = ''
        if item.get('image_variants'):
            srcset = ', '.join(f'{row["src"]} {row["width"]}w' for row in item['image_variants'])
            sizes = '82px' if variant == 'compact' else '(max-width: 640px) 102px, (max-width: 1150px) 155px, 190px'
            if variant == 'feature':
                sizes = '(max-width: 640px) calc(100vw - 36px), 400px'
            if lead:
                sizes = '(max-width: 640px) calc(100vw - 36px), (max-width: 1150px) 55vw, 560px'
            if variant == 'article':
                sizes = '(max-width: 900px) calc(100vw - 50px), 850px'
            responsive = f' srcset="{esc(srcset)}" sizes="{sizes}"'
        return f'<img class="story-image" src="{esc(item["image"])}"{responsive} alt="" width="960" height="600" {loading}>'

    def header(self, active='home'):
        day = parse_date(self.built_at).astimezone(BEIJING)
        weekday = '一二三四五六日'[day.weekday()]
        links = [('home', '/', '首页'), ('news', '/news.html', '最新资讯')]
        nav = ''.join(f'<a href="{url}" {"aria-current=page" if active == key else ""}>{label}</a>' for key, url, label in links)
        nav += ''.join(f'<a href="/news.html?category={key}">{value[0]}</a>' for key, value in CATEGORIES.items())
        nav += f'<a href="/projects.html" {"aria-current=page" if active == "topics" else ""}>专题</a>'
        return f'''<a class="skip-link" href="#main">跳到正文</a>
<header class="site-header">
  <div class="utility-band"><div class="utility-bar wrap"><span>{day:%Y 年 %m 月 %d 日} · 星期{weekday}</span><div><a href="/sources.html">资讯来源</a><a href="/about.html">关于我们</a><a href="/rss.xml">{icon('rss')}RSS</a></div></div></div>
  <div class="masthead wrap"><a class="brand" href="/" aria-label="前沿科技观察 首页"><span class="brand-mark">{icon('scan-line')}</span><span><strong>{SITE_TITLE}</strong><small>FRONTIER TECH OBSERVER</small></span></a>
    <span class="masthead-note">追踪技术进展，连接真实世界。</span>
    <div class="header-tools"><button class="icon-button" type="button" id="search-toggle" aria-expanded="false" aria-controls="header-search" aria-label="搜索资讯" title="搜索资讯">{icon('search')}</button><a class="icon-button saved-link" href="/saved.html" aria-label="稍后读" title="稍后读">{icon('bookmark')}<span id="saved-count" hidden></span></a><button class="icon-button" type="button" id="theme-toggle" aria-label="切换深色模式" title="切换深色模式">{icon('moon', 'theme-moon')}{icon('sun', 'theme-sun')}</button><a class="subscribe-button" href="/rss.xml">{icon('rss')}<span>订阅资讯</span></a><button class="icon-button menu-toggle" type="button" id="menu-toggle" aria-expanded="false" aria-controls="main-nav" aria-label="打开导航">{icon('menu')}</button></div>
  </div>
  <div id="header-search" class="header-search wrap" hidden><form action="/news.html" role="search"><label class="sr-only" for="global-query">搜索资讯</label>{icon('search')}<input id="global-query" type="search" name="q" placeholder="搜索模型、公司、产品或关键词" maxlength="120"><button class="button button-dark" type="submit">搜索</button></form></div>
  <nav class="main-nav wrap" id="main-nav" aria-label="主导航">{nav}</nav>
</header>'''

    def footer(self):
        return f'''<footer class="site-footer"><div class="wrap footer-top"><div><a class="footer-brand" href="/">{icon('scan-line')}{SITE_TITLE}</a><p>关注模型、产品和技术走入现实的每一步。</p></div><a class="button button-lime" href="/rss.xml">{icon('rss')}订阅 RSS{icon('arrow-up-right')}</a></div><div class="wrap footer-bottom"><span>© {parse_date(self.built_at).year} {SITE_TITLE}</span><nav aria-label="页脚导航"><a href="/sources.html">资讯来源</a><a href="/archive.html">往期档案</a><a href="/about.html#editorial">内容准则</a><a href="/contact.html">联系与反馈</a></nav><span>独立科技资讯索引</span></div></footer><div class="toast" id="toast" role="status" aria-live="polite" hidden></div><button class="back-top icon-button" id="back-top" type="button" aria-label="返回顶部" title="返回顶部" hidden>{icon('arrow-up')}</button>'''

    def document(self, title, content, path='/', active='home', description='', item=None, body_class=''):
        path = public_route(path)
        if item and item.get('canonical_slug'):
            path = '/articles/' + item['canonical_slug']
        description = description or '追踪汽车、数码、人工智能、芯片与前沿科技，汇集官方发布、专业媒体与研究机构的最新进展。'
        image = (item or {}).get('image') or next((row['image'] for row in self.current if row.get('image')), '')
        metadata = dict(type='WebSite', name=SITE_TITLE, url=SITE_URL)
        if item:
            display_title = item.get('title_zh') or item['title']
            display_summary = item.get('summary_zh') or item.get('summary') or display_title
            metadata = {'@type': 'NewsArticle', 'headline': display_title, 'url': SITE_URL + path,
                        'dateModified': item.get('published_at') or item['first_seen'],
                        'description': display_summary,
                        'isBasedOn': item['url'], 'inLanguage': 'zh-CN' if item.get('title_zh') or item.get('summary_zh') else item.get('lang', 'en'),
                        'publisher': {'@type': 'Organization', 'name': SITE_TITLE, 'url': SITE_URL}}
            if item.get('title_zh'):
                metadata['alternateName'] = item['title']
            if item.get('published_at'):
                metadata['datePublished'] = item['published_at']
            if image:
                metadata['image'] = SITE_URL + image
            if public_route(item['url']).rstrip('/') == (SITE_URL + path).rstrip('/'):
                metadata.pop('isBasedOn', None)
        else:
            metadata['@type'] = metadata.pop('type')
        metadata['@context'] = 'https://schema.org'
        json_ld = json.dumps(metadata, ensure_ascii=False).replace('<', '\\u003c')
        og_image = f'<meta property="og:image" content="{SITE_URL}{esc(image)}"><meta name="twitter:card" content="summary_large_image">' if image else ''
        if path == '/saved':
            og_image += '<meta name="robots" content="noindex,follow">'
        document = f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark"><meta name="site-version" content="2"><script>{THEME_BOOTSTRAP}</script><title>{esc(title)} · {SITE_TITLE}</title><meta name="description" content="{esc(description)}"><link rel="canonical" href="{SITE_URL}{esc(path)}"><meta property="og:site_name" content="{SITE_TITLE}"><meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(description)}"><meta property="og:type" content="{'article' if item else 'website'}"><meta property="og:url" content="{SITE_URL}{esc(path)}">{og_image}<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml"><link rel="stylesheet" href="{self.assets['css']}"><script src="{self.assets['js']}" defer></script><link rel="alternate" type="application/rss+xml" title="{SITE_TITLE} RSS" href="/rss.xml"><script type="application/ld+json">{json_ld}</script></head><body class="{esc(body_class)}" data-index-url="/data/search.json?v={self.index_version}">{self.header(active)}{content}{self.footer()}</body></html>'''
        return clean_document(document)

    def write(self, name, title, content, **kwargs):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.document(title, content, path='/' if name == 'index.html' else '/' + name, **kwargs), encoding='utf-8')

    def section_head(self, title, eyebrow='', link='', link_label='查看全部'):
        more = f'<a class="text-link" href="{link}">{link_label}{icon("arrow-up-right")}</a>' if link else ''
        return f'<div class="section-heading"><div>{f"<span class=eyebrow>{eyebrow}</span>" if eyebrow else ""}<h2>{title}</h2></div>{more}</div>'

    def display_title(self, item):
        return item.get('title_zh') or item['title']

    def display_summary(self, item):
        return item.get('summary_zh') or item.get('summary', '')

    def title_markup(self, item):
        title = self.display_title(item)
        language = ' lang="en"' if item.get('lang') == 'en' and not item.get('title_zh') else ''
        return f'<span{language}>{esc(title)}</span>'

    def story_card(self, item, variant='row'):
        href = article_link(item)
        summary = self.display_summary(item)
        summary_language = ' lang="zh-CN"' if item.get('summary_zh') else ' lang="en"' if item.get('lang') == 'en' else ''
        image = self.image(item, variant=variant)
        figure = f'<a class="story-visual" href="{href}" tabindex="-1" aria-hidden="true">{image}</a>' if image else ''
        search = ' '.join([item['title'], item.get('title_zh', ''), item.get('summary', ''), item.get('summary_zh', ''), item['source'], CATEGORIES.get(item['category'], ('',))[0]]).casefold()
        originals = ''
        if item.get('title_zh'):
            originals += f' data-original-title="{esc(item["title"])}"'
        if item.get('summary_zh'):
            originals += f' data-original-summary="{esc(item.get("summary", ""))}"'
        return f'''<article class="story-item story-{variant} {'has-image' if image else 'text-story'}" data-slug="{esc(item['slug'])}" data-lang="{esc(item.get('lang', 'en'))}" data-category="{esc(item['category'])}" data-source="{esc(item['source_id'])}" data-search="{esc(search)}" data-date="{article_time(item).timestamp():.0f}"{originals}>{figure}<div class="story-content">{self.source_meta(item)}<h3><a href="{href}">{self.title_markup(item)}</a></h3>{f'<p class="story-summary"{summary_language}>{esc(summary)}</p>' if summary else ''}<div class="story-bottom"><a class="read-link" href="{href}">查看摘要{icon('arrow-up-right')}</a>{self.save_button(item)}</div></div></article>'''

    def briefs(self, items, title='快讯速览'):
        rows = ''.join(f'<li><span class="brief-number">{index:02d}</span><div><a href="{article_link(item)}">{self.title_markup(item)}</a><div class="brief-meta"><span>{esc(item["source"])}</span>{self.time(item)}</div></div></li>' for index, item in enumerate(items, 1))
        return f'<section class="briefs">{self.section_head(title, "THE BRIEF")}<ol>{rows}</ol><a class="text-link" href="/news.html">全部资讯{icon("arrow-right")}</a></section>'

    def sidebar(self):
        kinds = Counter(item.get('kind') for item in self.current)
        source_links = ''.join(f'<a href="/news.html?source={source["id"]}"><span class="source-initial">{esc(source["name"][:2])}</span><span>{esc(source["name"])}</span>{icon("arrow-up-right")}</a>' for source in SOURCES[:7])
        return f'''<aside class="sidebar"><section class="sidebar-section">{self.section_head('值得关注', 'ON THE RADAR', '/sources.html', '全部来源')}<div class="source-links">{source_links}</div></section><section class="subscription-panel"><span class="eyebrow">STAY IN THE LOOP</span>{icon('rss', 'subscription-icon')}<h2>把重要进展，<br>留在阅读列表里。</h2><p>模型、产品、开源与产业动态。</p><a class="button button-dark" href="/rss.xml">订阅 RSS{icon('arrow-up-right')}</a><button class="text-button" type="button" data-copy="{SITE_URL}/rss.xml">{icon('copy')}复制订阅地址</button></section><section class="sidebar-section source-note"><h2>来源透明，信息可追溯。</h2><p>官方发布 {kinds.get('official', 0)} 条 · 研究机构 {kinds.get('research', 0)} 条<br>媒体报道 {kinds.get('media', 0)} 条 · 社区讨论 {kinds.get('community', 0)} 条</p><a class="text-link" href="/about.html#editorial">内容准则{icon('arrow-up-right')}</a></section></aside>'''

    def render_home(self):
        lead = lead_story(self.current, self.built_at)
        secondary = diverse_stories(self.current, 3, excluded=[lead])
        briefs = diverse_stories(self.current, 5, excluded=[lead] + secondary)
        featured = [lead] + secondary + briefs
        latest = []
        for item in self.current:
            if item not in featured and not is_repeated_headline(item, featured + latest):
                latest.append(item)
            if len(latest) == 10:
                break
        lead_image = self.image(lead, lead=True)
        figure = f'<a class="lead-image" href="{article_link(lead)}" tabindex="-1" aria-hidden="true">{lead_image}</a>' if lead_image else ''
        source_count = len({item['source_id'] for item in self.current})
        fresh_rows = ''.join(self.story_card(item) for item in latest)
        topics = ''.join(f'<a class="topic-strip-item" href="/news.html?category={key}">{icon(re.sub(r"(?<!^)(?=[A-Z])", "-", value[1]).lower().replace("code2", "code-2").replace("globe2", "globe-2"))}<span>{value[0]}</span><span class="topic-count">{self.counts[key]:02d}</span>{icon("arrow-up-right")}</a>' for key, value in CATEGORIES.items())
        research = diverse_stories([item for item in self.current if item['kind'] in ('official', 'research')], 3, excluded=featured + latest)
        content = f'''<main id="main" class="wrap home-main"><div class="edition-heading"><div><span class="live-dot"></span><h1>今日关注</h1><span class="edition-en">THE DAILY EDIT</span></div><span>{source_count} 个资讯来源 <span class="separator">/</span> 更新于 {date_label(self.built_at, True)} CST</span></div>
<section class="lead-section" aria-label="头条与快讯"><article class="lead-story" data-slug="{esc(lead['slug'])}">{figure}<div class="lead-content">{self.source_meta(lead)}<h2><a href="{article_link(lead)}">{self.title_markup(lead)}</a></h2><p>{esc(self.display_summary(lead))}</p><a class="text-link" href="{article_link(lead)}">阅读这条资讯{icon('arrow-up-right')}</a></div></article><div class="secondary-stories">{''.join(self.story_card(item, 'compact') for item in secondary)}</div>{self.briefs(briefs)}</section>
<nav class="topic-strip" aria-label="资讯分类">{topics}</nav>
<div class="content-with-sidebar"><section class="latest-section">{self.section_head('最新资讯', 'LATEST STORIES', '/news.html')}<div class="story-list">{fresh_rows}</div><a class="button button-outline all-stories" href="/news.html">浏览全部资讯{icon('arrow-right')}</a></section>{self.sidebar()}</div>
<section class="from-source-section">{self.section_head('来自技术现场', 'FIRST-HAND SIGNALS', '/sources.html', '认识这些来源')}<div class="feature-grid">{''.join(self.story_card(item, 'feature') for item in research)}</div></section></main>'''
        self.write('index.html', '汽车、数码与科技资讯', content)

    def render_news(self):
        categories = '<a class="filter-tab active" href="/news.html" data-filter="all" aria-current="true">全部<span>' + str(len(self.current)) + '</span></a>'
        categories += ''.join(f'<a class="filter-tab" href="/news.html?category={key}" data-filter="{key}">{value[0]}<span>{self.counts[key]}</span></a>' for key, value in CATEGORIES.items())
        options = ''.join(f'<option value="{source["id"]}">{source["name"]}</option>' for source in SOURCES)
        options += '<option value="archive">历史收录</option>'
        topic_links = ''.join(f'<a href="/news?q={esc(topic)}" data-topic-query="{esc(topic)}"><span aria-hidden="true">#</span>{esc(topic)}</a>' for topic in ['OpenAI', 'Claude', 'Gemini', 'DeepSeek', 'AI Agent', '机器人'])
        content = f'''<main id="main" class="wrap page-main"><header class="page-heading"><span class="eyebrow">THE NEWSROOM</span><h1>最新资讯<span class="heading-dot">.</span></h1><p>来自全球技术团队、研究机构与科技媒体的最新进展。</p></header><div class="news-workspace"><section class="news-feed" aria-label="资讯列表"><form class="news-search" id="news-search" action="/news.html" role="search">{icon('search')}<label class="sr-only" for="news-query">搜索资讯</label><input type="search" id="news-query" name="q" placeholder="搜索模型、产品、公司或关键词" maxlength="120"><button class="text-button" type="submit">搜索{icon('arrow-right')}</button></form><nav class="filter-tabs" aria-label="按主题筛选">{categories}</nav><div class="filter-toolbar"><p id="result-count" aria-live="polite">共 {len(self.current)} 条资讯</p><div><label class="sr-only" for="source-filter">筛选资讯来源</label><select id="source-filter"><option value="all">全部来源</option>{options}</select><label class="sr-only" for="sort-filter">资讯排序</label><select id="sort-filter"><option value="newest">最新发布</option><option value="oldest">最早发布</option></select></div></div><div class="story-list" id="filterable-stories">{''.join(self.story_card(item) for item in self.current)}</div><div class="empty-state" id="news-empty" hidden>{icon('search')}<h2>没有找到相关资讯</h2><p>当前筛选条件下暂无结果。</p><button class="button button-outline" id="reset-filters" type="button">清除筛选</button></div><div class="load-more-wrap"><button class="button button-outline" id="load-more" type="button" hidden>加载更多{icon('plus')}</button></div><div class="archive-link"><a class="text-link" href="/archive.html">查阅往期档案{icon('arrow-up-right')}</a></div></section>{self.sidebar()}</div></main>'''
        content = content.replace('<nav class="filter-tabs"', f'<nav class="topic-queries" aria-label="追踪话题"><span>追踪话题</span>{topic_links}</nav><nav class="filter-tabs"', 1)
        content = content.replace('<select id="sort-filter"><option', '<select id="sort-filter"><option value="relevance">相关度</option><option', 1)
        filters = '<label class="sr-only" for="language-filter">原文语言</label><select id="language-filter"><option value="all">全部语言</option><option value="zh">中文原文</option><option value="en">英文原文</option></select><label class="sr-only" for="period-filter">发布时间范围</label><select id="period-filter"><option value="all">全部时间</option><option value="24h">最近 24 小时</option><option value="7d">最近 7 天</option><option value="30d">最近 30 天</option></select>'
        content = content.replace('<label class="sr-only" for="source-filter">', filters + '<label class="sr-only" for="source-filter">', 1)
        scopes = f'<div class="search-scope"><div class="scope-switch" role="group" aria-label="检索范围"><button type="button" data-search-scope="recent" aria-pressed="true">最近 {len(self.current)} 条</button><button type="button" data-search-scope="all" aria-pressed="false">全站 {len(self.articles):,} 条</button></div><button type="button" class="text-button" id="clear-active-filters" hidden>清除筛选{icon("x")}</button></div>'
        content = content.replace('<div class="filter-toolbar">', scopes + '<div class="filter-toolbar">', 1)
        warning = '<div class="search-warning" id="search-warning" role="status" hidden><p>往期索引暂不可用，当前结果仅含最近资讯。</p><button class="text-button" id="retry-search" type="button">重试全站搜索</button></div>'
        content = content.replace('<div class="story-list" id="filterable-stories">', warning + f'<h2 class="sr-only">资讯列表</h2><div class="story-list" id="filterable-stories" data-total="{len(self.current)}">', 1)
        content = content.replace('来自全球技术团队、研究机构与科技媒体的最新进展。', '汽车、数码、AI、芯片与前沿科技，按主题追踪最新进展。')
        content = content.replace('搜索模型、产品、公司或关键词', '搜索汽车、手机、模型、公司或关键词')
        self.write('news.html', '最新资讯', content, active='news', body_class='news-page')

    def render_article(self, item):
        source = SOURCE_MAP.get(item.get('source_id'))
        source_description = source['description'] if source else '历史收录来源，原始内容及更正以发布方页面为准。'
        kind = KIND_LABELS.get(item.get('kind'), '历史收录')
        related = [row for row in self.current if row['slug'] != item['slug'] and row['category'] == item['category']][:3]
        if len(related) < 3:
            related += [row for row in self.current if row['slug'] != item['slug'] and row not in related][:3 - len(related)]
        summary = item.get('summary', '')
        translated_summary = item.get('summary_zh', '')
        if translated_summary:
            excerpt_block = f'<p class="article-excerpt" lang="zh-CN">{esc(translated_summary)}</p>'
            if summary:
                excerpt_block += f'<p class="article-source-excerpt" lang="en"><span lang="zh-CN">原文摘要</span>{esc(summary)}</p>'
        elif summary:
            excerpt_block = f'<p class="article-excerpt" {"lang=en" if item.get("lang") == "en" else ""}>{esc(summary)}</p>'
        else:
            excerpt_block = '<p class="article-excerpt muted">该订阅源未提供公开摘要。</p>'
        legacy_note = '<p class="archive-notice">历史收录条目，相关产品与信息可能已有后续变化。</p>' if item.get('legacy') else ''
        image = self.image(item, lead=True, variant='article')
        figure = f'<figure class="article-figure">{image}<figcaption>图片来自 {esc(item["source"])} 的公开发布页面。</figcaption></figure>' if image else ''
        publication = '原始发布时间' if item.get('published_at') else '本站收录时间'
        has_original = public_route(item['url']).rstrip('/') != public_route(SITE_URL + article_link(item)).rstrip('/')
        translated_title = item.get('title_zh', '')
        original_title = f'<p class="article-original-title" lang="en"><span lang="zh-CN">机器翻译 · 英文原题</span>{esc(item["title"])}</p>' if translated_title else ''
        summary_heading = '来源摘要 <span class="translation-label">机器翻译</span>' if translated_summary else '来源摘要'
        content = f'''<div class="reading-progress" id="reading-progress" aria-hidden="true"></div><main id="main" class="wrap article-main"><nav class="breadcrumbs" aria-label="面包屑"><a href="/">首页</a>{icon('chevron-right')}<a href="/news.html?category={esc(item['category'])}">{CATEGORIES.get(item['category'], CATEGORIES['products'])[0]}</a>{icon('chevron-right')}<span>资讯摘要</span></nav><div class="article-layout"><article class="article-body"><header class="article-header">{self.source_meta(item)}<h1 {'lang=en' if item.get('lang') == 'en' and not translated_title else ''}>{esc(self.display_title(item))}</h1>{original_title}<div class="article-byline"><span class="editor-mark">{icon('scan-line')}</span><span>{SITE_TITLE}<small>{kind} · 摘要索引</small></span><div class="article-actions">{self.save_button(item)}<button class="icon-button" type="button" id="share-article" aria-label="分享这条资讯" title="分享资讯">{icon('share-2')}</button><button class="icon-button" type="button" data-copy="{SITE_URL}{article_link(item)}" aria-label="复制资讯链接" title="复制链接">{icon('link')}</button></div></div></header>{legacy_note}{figure}<section class="article-summary-section"><span class="eyebrow">AT A GLANCE</span><h2>{summary_heading}</h2>{excerpt_block}<a class="button button-dark original-link" href="{esc(item['url'])}" target="_blank" rel="noopener noreferrer">前往 {esc(item['source'])} 阅读原文{icon('arrow-up-right')}</a></section><section class="article-context"><h2>发布信息</h2><dl><div><dt>资讯来源</dt><dd>{esc(item['source'])} · {kind}</dd></div><div><dt>{publication}</dt><dd><time datetime="{esc(item.get('published_at') or item['first_seen'])}">{date_label(item.get('published_at') or item['first_seen'])}（北京时间）</time></dd></div><div><dt>原文语言</dt><dd>{'英语' if item.get('lang') == 'en' else '中文'}</dd></div></dl><p class="editorial-note">本站展示公开订阅源的标题与简短摘要，不替代原始报道。完整内容、图片版权与后续更正归原发布方。</p></section></article><aside class="article-sidebar"><section class="original-source"><span class="eyebrow">THE ORIGINAL SOURCE</span><span class="source-avatar">{esc(item['source'][:2])}</span><h2>{esc(item['source'])}</h2><span class="source-type">{kind}</span><p>{source_description}</p><a class="button button-outline" href="{esc(item['url'])}" target="_blank" rel="noopener noreferrer">阅读原文{icon('arrow-up-right')}</a><a class="text-link" href="/sources.html">查看来源目录{icon('arrow-right')}</a></section><div class="article-sidebar-note">{icon('clock')}<span>时间均为北京时间<br>原文内容以发布方为准</span></div></aside></div><section class="related-section">{self.section_head('继续关注', 'RELATED STORIES', '/news.html')}<div class="feature-grid">{''.join(self.story_card(row, 'feature') for row in related)}</div></section></main>'''
        if not has_original:
            primary_link = f'<a class="button button-dark original-link" href="{esc(item["url"])}" target="_blank" rel="noopener noreferrer">前往 {esc(item["source"])} 阅读原文{icon("arrow-up-right")}</a>'
            secondary_link = f'<a class="button button-outline" href="{esc(item["url"])}" target="_blank" rel="noopener noreferrer">阅读原文{icon("arrow-up-right")}</a>'
            content = content.replace(primary_link, '<p class="archive-notice">此历史条目的原始来源链接缺失，暂不能提供原文入口。</p>')
            content = content.replace(secondary_link, '')
        else:
            primary_link = f'<a class="button button-dark original-link" href="{esc(item["url"])}" target="_blank" rel="noopener noreferrer">前往 {esc(item["source"])} 阅读原文{icon("arrow-up-right")}</a>'
            content = content.replace(primary_link, '', 1)
            content = content.replace('</header>', f'<div class="article-original-action">{primary_link}</div></header>', 1)
        self.write('articles/' + item['slug'] + '.html', self.display_title(item), content, active='news', description=translated_summary or summary or self.display_title(item), item=item, body_class='article-page')

    def render_topics(self):
        blocks = []
        for index, (key, (label, icon_name, description)) in enumerate(CATEGORIES.items(), 1):
            rows = [item for item in self.current if item['category'] == key][:3]
            stories = ''.join(self.story_card(row, 'feature') for row in rows) or '<p class="muted">本轮暂无该主题的更新。</p>'
            blocks.append(f'<section class="topic-section" id="{key}"><div class="topic-heading"><div><span class="eyebrow">TOPIC / 0{index}</span><h2>{label}</h2><p>{description}</p></div><a class="text-link" href="/news.html?category={key}">全部 {self.counts[key]} 条{icon("arrow-up-right")}</a></div><div class="feature-grid">{stories}</div></section>')
        jump_links = ''.join(f'<a href="#{key}">{label}{icon("arrow-down")}</a>' for key, (label, _, _) in CATEGORIES.items())
        content = f'<main id="main" class="wrap page-main"><header class="page-heading"><span class="eyebrow">THE BIG PICTURE</span><h1>专题观察<span class="heading-dot">.</span></h1><p>沿着五条技术主线，持续跟踪 AI 的下一步。</p></header><nav class="topic-jumps" aria-label="专题目录">{jump_links}</nav>{"".join(blocks)}</main>'
        content = content.replace('沿着五条技术主线，持续跟踪 AI 的下一步。', '从汽车与数码，到人工智能与科学发现，持续追踪技术走入生活的每一步。')
        self.write('projects.html', '专题观察', content, active='topics')

    def render_sources(self):
        cards = []
        successful = 0
        for source in SOURCES:
            status = self.statuses.get(source['id'], {})
            ok = status.get('ok', False)
            successful += bool(ok)
            state = '采集成功' if ok else '暂时不可用' if status else '等待采集'
            state_class = 'ok' if ok else 'unavailable'
            checked = date_label(status.get('checked_at'), True)
            count = sum(row['source_id'] == source['id'] for row in self.current)
            cards.append(f'<article class="source-directory-card"><div class="source-card-top"><span class="source-avatar">{esc(source["name"][:2])}</span><span class="status-badge {state_class}"><span></span>{state}</span></div><span class="eyebrow source-kind">{KIND_LABELS[source["kind"]]} · {"中文" if source["lang"] == "zh" else "ENGLISH"}</span><h2><a href="{esc(source["url"])}" target="_blank" rel="noopener noreferrer">{esc(source["name"])}{icon("arrow-up-right")}</a></h2><p>{source["description"]}</p><div class="source-card-bottom"><a href="/news.html?source={source["id"]}">{count} 条在列资讯{icon("arrow-right")}</a><span>{checked} 检查</span></div></article>')
        content = f'<main id="main" class="wrap page-main"><header class="page-heading"><span class="eyebrow">OPEN SOURCES, CLEAR CONTEXT</span><h1>资讯来源<span class="heading-dot">.</span></h1><p>从一手发布到专业报道，每一条资讯都有来处。</p></header><div class="source-stats"><div><strong>{len(SOURCES):02d}</strong><span>公开订阅源</span></div><div><strong>{successful:02d}</strong><span>本轮采集成功</span></div><div><strong>6h</strong><span>计划更新间隔</span></div><p>最近检查 {date_label(self.built_at)} CST<br>状态反映最近一次采集结果。</p></div><div class="source-directory">{"".join(cards)}</div><section class="source-policy"><h2>来源如何进入这里</h2><p>优先采用官方博客、研究机构和专业媒体的公开 RSS / Atom。社区讨论单独标注；同一原始链接去重；通用科技订阅源按 AI 主题筛选。原始发布时间与本站收录时间分别记录。</p><a class="text-link" href="/contact.html">推荐资讯来源{icon("arrow-up-right")}</a></section></main>'
        content = content.replace('通用科技订阅源按 AI 主题筛选', '综合科技订阅源覆盖汽车、数码、AI、科学与互联网，并按内容分类')
        self.write('sources.html', '资讯来源', content, active='sources')

    def render_info(self):
        about = '''<header class="page-heading"><span class="eyebrow">ABOUT THE OBSERVER</span><h1>关注技术，也关注它的去向<span class="heading-dot">.</span></h1><p>前沿科技观察是一份独立的 AI 科技资讯索引。</p></header><div class="prose-layout"><article class="prose"><h2>我们关注什么</h2><p>模型能力如何进步，产品如何被使用，开发者如何工作，以及芯片、机器人和技术治理如何影响现实生活。这些变化值得持续跟踪，也值得回到原始信息核对。</p><p>这里汇集中文科技报道、国际专业媒体与技术团队的一手发布，为每条资讯保留来源、发布时间和原文入口。</p><h2 id="editorial">内容准则</h2><h3>出处清楚</h3><p>标题与简短摘要来自公开订阅源。官方发布、媒体报道、研究机构和社区讨论分别标注，社区热度不作为事实真实性的证明。</p><h3>保留上下文</h3><p>保留原始标题与原文语言，不把通用段落包装成原创报道。来源没有提供摘要时明确说明。历史条目保留原链接，并提示时效性。</p><h3>时间准确</h3><p>优先展示原始发布时间；无法确定时标注本站收录时间。RSS 使用稳定的条目标识，避免把旧消息重新标记为新发布。</p><h3>尊重原作者</h3><p>本站提供发现与索引，不转载完整报道。文章与图片版权归原发布方；完整论证、数据和后续更正以原文为准。</p><h2>更正与反馈</h2><p>如发现标题、来源、时间或版权问题，请附上对应页面地址与更正依据。收到后会核对并处理。</p><a class="button button-dark" href="/contact.html">联系与反馈</a></article><aside class="about-aside"><span class="eyebrow">OUR FOCUS</span><h2>五个方向，<br>一条技术主线。</h2><ul><li>大模型与研究</li><li>AI 产品与应用</li><li>开发者工具</li><li>智能硬件</li><li>产业与政策</li></ul></aside></div>'''
        about = about.replace('独立的 AI 科技资讯索引', '独立的综合科技资讯索引')
        about = about.replace('保留原始标题与原文语言，不把通用段落包装成原创报道。', '保留原始标题与原文语言。英文资讯可提供中文机器翻译，译文仅供参考，具体内容以原文为准。')
        about = about.replace('模型能力如何进步，产品如何被使用，开发者如何工作，以及芯片、机器人和技术治理如何影响现实生活。', '汽车与出行如何变化，手机、电脑和影像产品如何迭代，人工智能、芯片、科学发现与开发工具如何影响现实生活。')
        about = about.replace('五个方向，<br>一条技术主线。', '从科技现场，<br>到日常生活。')
        about = about.replace('<ul><li>大模型与研究</li>', '<ul><li>汽车与出行</li><li>数码与消费电子</li><li>前沿科技与科学</li><li>大模型与研究</li>')
        self.write('about.html', '关于我们与内容准则', f'<main id="main" class="wrap page-main">{about}</main>', active='about')
        contact = f'''<header class="page-heading"><span class="eyebrow">LET’S TALK</span><h1>联系与反馈<span class="heading-dot">.</span></h1><p>报道线索、来源推荐、内容更正与合作沟通。</p></header><div class="contact-layout"><section class="contact-primary"><span class="eyebrow">GET IN TOUCH</span><h2>有值得关注的进展？</h2><p>也欢迎指出我们遗漏的细节。</p><div class="contact-channel"><span>QQ</span><strong>2012666862</strong><button class="icon-button" type="button" data-copy="2012666862" aria-label="复制 QQ 号码" title="复制 QQ 号码">{icon('copy')}</button></div><a class="text-link" href="/sources.html">查看现有资讯来源{icon('arrow-up-right')}</a></section><section class="contact-details"><div><span>01</span><h2>报道与来源推荐</h2><p>请附公开链接、发布方和相关背景，便于核对。</p></div><div><span>02</span><h2>更正与版权</h2><p>请附本站页面地址、具体问题与原始依据。</p></div><div><span>03</span><h2>内容合作</h2><p>科技产品、开发者工具与创新硬件相关合作。</p></div></section></div>'''
        self.write('contact.html', '联系与反馈', f'<main id="main" class="wrap page-main">{contact}</main>', active='contact')

    def render_library(self):
        for mode, name, title, eyebrow, description in [
            ('saved', 'saved.html', '稍后读', 'YOUR READING LIST', '值得留意的进展，留一点时间慢慢读。'),
            ('archive', 'archive.html', '往期档案', 'THE ARCHIVE', '回看技术变化的来路。历史条目保留原始来源与收录时间。')]:
            fallback = ''.join(self.story_card(row) for row in self.articles[:18]) if mode == 'archive' else ''
            empty_copy = '暂无收藏的资讯' if mode == 'saved' else '没有找到相关条目'
            search = f'<div class="news-search">{icon("search")}<label class="sr-only" for="library-query">搜索{title}</label><input id="library-query" type="search" placeholder="搜索{title}" maxlength="120"></div>'
            content = f'<main id="main" class="wrap page-main library-page" data-library="{mode}"><header class="page-heading"><span class="eyebrow">{eyebrow}</span><h1>{title}<span class="heading-dot">.</span></h1><p>{description}</p></header><div class="library-toolbar">{search}<p id="library-count" aria-live="polite">{"正在读取收藏" if mode == "saved" else str(len(self.articles)) + " 条收录"}</p></div><div class="story-list" id="library-list">{fallback}</div><div class="empty-state" id="library-empty" hidden>{icon("bookmark" if mode == "saved" else "archive")}<h2>{empty_copy}</h2><a class="button button-dark" href="/news.html">浏览最新资讯{icon("arrow-right")}</a></div><div class="load-more-wrap"><button id="library-more" class="button button-outline" type="button" hidden>加载更多{icon("plus")}</button></div><noscript><p class="archive-notice">收藏功能需要启用 JavaScript。<a href="/news.html">浏览资讯</a></p></noscript></main>'
            self.write(name, title, content, active=mode)

    def render_discovery(self):
        rss = ET.Element('rss', {'version': '2.0', 'xmlns:atom': 'http://www.w3.org/2005/Atom'})
        channel = ET.SubElement(rss, 'channel')
        for key, value in [('title', SITE_TITLE), ('link', SITE_URL + '/'), ('description', '汽车、数码、人工智能、芯片与前沿科技资讯索引。'), ('language', 'zh-CN'), ('lastBuildDate', format_datetime(parse_date(self.built_at)))]:
            ET.SubElement(channel, key).text = value
        ET.SubElement(channel, 'atom:link', {'href': SITE_URL + '/rss.xml', 'rel': 'self', 'type': 'application/rss+xml'})
        for item in self.current:
            entry = ET.SubElement(channel, 'item')
            rss_description = item.get('summary_zh') or item.get('summary') or self.display_title(item)
            if item.get('title_zh') or item.get('summary_zh'):
                rss_description = '中文为机器翻译。\n\n' + rss_description
            if item.get('title_zh'):
                rss_description += '\n\n英文原题：' + item['title']
            if item.get('summary_zh') and item.get('summary'):
                rss_description += '\n\n英文摘要：' + item['summary']
            for key, value in [('title', self.display_title(item)), ('link', public_route(SITE_URL + article_link(item))), ('guid', SITE_URL + article_link(item)), ('pubDate', format_datetime(article_time(item))), ('description', rss_description), ('category', CATEGORIES[item['category']][0])]:
                ET.SubElement(entry, key).text = value
            ET.SubElement(entry, 'source', {'url': SOURCE_MAP[item['source_id']]['feed']}).text = item['source']
        xml = ET.tostring(rss, encoding='utf-8', xml_declaration=True)
        (self.root / 'rss.xml').write_bytes(xml)
        (self.root / 'feed.xml').write_bytes(xml)
        sitemap = ET.Element('urlset', {'xmlns': 'http://www.sitemaps.org/schemas/sitemap/0.9'})
        paths = ['/', '/news.html', '/projects.html', '/sources.html', '/about.html', '/contact.html', '/archive.html']
        for path in paths:
            url = ET.SubElement(sitemap, 'url')
            ET.SubElement(url, 'loc').text = public_route(SITE_URL + path)
        for item in self.articles:
            url = ET.SubElement(sitemap, 'url')
            ET.SubElement(url, 'loc').text = public_route(SITE_URL + article_link(item))
            ET.SubElement(url, 'lastmod').text = article_time(item).date().isoformat()
        (self.root / 'sitemap.xml').write_bytes(ET.tostring(sitemap, encoding='utf-8', xml_declaration=True))
        (self.root / 'robots.txt').write_text(f'User-agent: *\nAllow: /\nDisallow: /saved\nDisallow: /scripts/\nDisallow: /tests/\nSitemap: {SITE_URL}/sitemap.xml\n', encoding='utf-8')
        not_found = f'<main id="main" class="wrap page-main error-page"><span class="eyebrow">404 / PAGE NOT FOUND</span><h1>这一页暂时不在这里。</h1><p>继续看看正在发生的技术进展。</p><a class="button button-dark" href="/news.html">浏览最新资讯{icon("arrow-right")}</a></main>'
        self.write('404.html', '页面未找到', not_found)
        moved = '<main id="main" class="wrap page-main"><header class="page-heading"><h1>页面已迁移</h1><p>资讯内容已集中在最新资讯页。</p><a class="button button-dark" href="/news.html">前往资讯页</a></header></main>'
        self.write('api.html', '页面已迁移', moved)

    def build(self, migrate=False):
        if not self.current:
            raise ValueError('No current articles available for the newsroom')
        self.render_home()
        self.render_news()
        self.render_topics()
        self.render_sources()
        self.render_info()
        self.render_library()
        self.render_discovery()
        (self.root / 'articles').mkdir(exist_ok=True)
        for item in self.articles:
            path = self.root / 'articles' / (item['slug'] + '.html')
            if item.get('legacy') and path.exists() and not migrate:
                continue
            self.render_article(item)
