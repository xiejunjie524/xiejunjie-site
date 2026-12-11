"""Best-effort, cached English-to-Chinese translations for current news."""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from datetime import timedelta
from html import unescape
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from scripts.news_sources import USER_AGENT, parse_date, utc_now

TRANSLATION_URL = 'https://translate.googleapis.com/translate_a/single'
RETRY_AFTER = timedelta(hours=6)
REQUEST_INTERVAL = 1.2
RUN_BUDGET_SECONDS = 120
TRANSLATION_REVISION = 3
PROTECTED_NAMES = re.compile(r'\b(?:Gemini|Omniverse|SynthID|Nemotron|ChatGPT|OpenAI|Anthropic|Claude|DeepSeek|Copilot|Codex|RAG)\b', re.I)
CURATED_TRANSLATIONS = {
    'nvidia’s stock gives back its huang bump entirely': '英伟达股价完全回吐了黄仁勋带来的涨幅',
}
_request_lock = threading.Lock()
_next_request_at = 0.0
_google_retry_at = 0.0


def _read_translation(request, timeout):
    global _next_request_at
    with _request_lock:
        delay = _next_request_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _next_request_at = time.monotonic() + REQUEST_INTERVAL
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(1_000_000).decode('utf-8'))


def _restore_names(translated, protected):
    translated = re.sub(r'\s+', ' ', unescape(str(translated or ''))).strip()
    for index, name in enumerate(protected):
        marker = f'__NT{index}__'
        if marker not in translated:
            return ''
        translated = translated.replace(marker, name)
    return translated if re.search(r'[\u3400-\u9fff]', translated) else ''


def translate_text(text, timeout=8):
    global _google_retry_at
    text = str(text or '').strip()
    if not text or len(text) > 1200:
        return ''
    curated = CURATED_TRANSLATIONS.get(text.casefold())
    if curated:
        return curated
    prepared = re.sub(r'\bLLMs\b', 'large language models', text)
    prepared = re.sub(r'\bLLM\b', 'large language model', prepared)
    prepared = re.sub(r'\bAI agents?\b', 'AI 智能体', prepared, flags=re.I)
    prepared = re.sub(r'\bnormies\b', 'ordinary people', prepared, flags=re.I)
    prepared = re.sub(r'\bHuang bump\b', 'Jensen Huang-driven gains', prepared, flags=re.I)
    protected = []

    def protect(match):
        protected.append(match.group())
        return f'__NT{len(protected) - 1}__'

    prepared = PROTECTED_NAMES.sub(protect, prepared)
    if time.monotonic() >= _google_retry_at:
        try:
            query = urlencode({'client': 'gtx', 'sl': 'en', 'tl': 'zh-CN', 'dt': 't', 'q': prepared})
            request = Request(f'{TRANSLATION_URL}?{query}', headers={
                'User-Agent': USER_AGENT,
                'Accept': 'application/json',
            })
            payload = _read_translation(request, timeout)
            segments = payload[0] if isinstance(payload, list) and payload and isinstance(payload[0], list) else []
            translated = _restore_names(''.join(
                segment[0] for segment in segments
                if isinstance(segment, list) and segment and isinstance(segment[0], str)
            ), protected)
            if translated:
                return translated
        except Exception as error:
            detail = f'HTTP {error.code}' if isinstance(error, HTTPError) else type(error).__name__
            if isinstance(error, HTTPError) and error.code in (403, 429):
                _google_retry_at = time.monotonic() + 3600
            print(f'Google translation unavailable: {detail}; trying fallback', file=sys.stderr)
    return _restore_names(translate_mymemory(prepared, timeout=timeout), protected)


def translate_mymemory(text, timeout=8):
    if len(text.encode('utf-8')) > 500:
        return ''
    query = urlencode({'q': str(text or '').strip(), 'langpair': 'en|zh-CN'})
    request = Request(f'https://api.mymemory.translated.net/get?{query}', headers={
        'User-Agent': USER_AGENT,
        'Accept': 'application/json',
    })
    payload = _read_translation(request, timeout)
    if payload.get('responseStatus') != 200 or payload.get('quotaFinished'):
        return ''
    translated = unescape(str(payload.get('responseData', {}).get('translatedText') or '').strip())
    if not re.search(r'[\u3400-\u9fff]', translated):
        return ''
    return translated


def _translation_is_current(item, now):
    attempted = parse_date(item.get('translation_attempted_at'))
    attempted_revision = item.get('translation_attempted_revision', item.get('translation_revision'))
    return attempted is not None and now - attempted < RETRY_AFTER and attempted_revision == TRANSLATION_REVISION


def _translate_article(item, now, deadline):
    if time.monotonic() >= deadline:
        return 'skipped'
    needs_title = (not item.get('title_zh') or
                   item.get('title_zh_revision', item.get('translation_revision')) != TRANSLATION_REVISION)
    needs_summary = bool(item.get('summary')) and (not item.get('summary_zh') or
                       item.get('summary_zh_revision', item.get('translation_revision')) != TRANSLATION_REVISION)
    if (not (needs_title or needs_summary) or _translation_is_current(item, now)
            or time.monotonic() >= deadline):
        return 'skipped'
    try:
        title_updated = not needs_title
        summary_updated = not needs_summary
        if needs_title:
            translated = translate_text(item.get('title'))
            if translated:
                item['title_zh'] = translated
                item['title_zh_for'] = item['title']
                item['title_zh_revision'] = TRANSLATION_REVISION
                title_updated = True
        if needs_summary and time.monotonic() < deadline:
            translated = translate_text(item.get('summary'))
            if translated:
                item['summary_zh'] = translated
                item['summary_zh_for'] = item['summary']
                item['summary_zh_revision'] = TRANSLATION_REVISION
                summary_updated = True
        if title_updated and summary_updated:
            item['translation_revision'] = TRANSLATION_REVISION
        item['translation_attempted_at'] = now.isoformat()
        item['translation_attempted_revision'] = TRANSLATION_REVISION
        return 'translated' if item.get('title_zh') else 'fallback'
    except Exception as error:
        item['translation_attempted_at'] = now.isoformat()
        item['translation_attempted_revision'] = TRANSLATION_REVISION
        print(f'translation unavailable for {item.get("source_id", "unknown")}: {type(error).__name__}', file=sys.stderr)
        return 'fallback'


def translate_current_articles(current, now=None):
    """Cache translations for current English items; failures leave original text intact."""
    now = now or utc_now()
    candidates = [item for item in current if item.get('lang') == 'en']
    if not candidates:
        return 0
    counts = {'translated': 0, 'fallback': 0, 'skipped': 0}
    deadline = time.monotonic() + RUN_BUDGET_SECONDS
    for item in candidates:
        counts[_translate_article(item, now, deadline)] += 1
    if counts['translated'] or counts['fallback']:
        print(f"Chinese translations: {counts['translated']} translated, {counts['fallback']} using original text")
    return counts['translated']
