"""Best-effort, cached English-to-Chinese translations for current news."""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from scripts.news_sources import USER_AGENT, parse_date, utc_now

TRANSLATION_URL = 'https://translate.googleapis.com/translate_a/single'
RETRY_AFTER = timedelta(hours=24)
REQUEST_INTERVAL = 0.12
RUN_BUDGET_SECONDS = 60
TRANSLATION_REVISION = 2
PROTECTED_NAMES = re.compile(r'\b(?:Gemini|Omniverse|SynthID|Nemotron|ChatGPT|OpenAI|Anthropic|Claude|DeepSeek|Copilot|Codex|RAG)\b', re.I)
_request_lock = threading.Lock()
_next_request_at = 0.0


def translate_text(text, timeout=8):
    text = str(text or '').strip()
    if not text or len(text) > 1200:
        return ''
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
    query = urlencode({'client': 'gtx', 'sl': 'en', 'tl': 'zh-CN', 'dt': 't', 'q': prepared})
    request = Request(f'{TRANSLATION_URL}?{query}', headers={
        'User-Agent': USER_AGENT,
        'Accept': 'application/json',
    })
    global _next_request_at
    with _request_lock:
        delay = _next_request_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        _next_request_at = time.monotonic() + REQUEST_INTERVAL
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read(1_000_000).decode('utf-8'))
    segments = payload[0] if isinstance(payload, list) and payload and isinstance(payload[0], list) else []
    translated = ''.join(
        segment[0] for segment in segments
        if isinstance(segment, list) and segment and isinstance(segment[0], str)
    ).strip()
    translated = re.sub(r'\s+', ' ', translated)
    for index, name in enumerate(protected):
        marker = f'__NT{index}__'
        if marker not in translated:
            return ''
        translated = translated.replace(marker, name)
    if not translated or not re.search(r'[\u3400-\u9fff]', translated):
        return ''
    return translated


def _translation_is_current(item, now):
    attempted = parse_date(item.get('translation_attempted_at'))
    return attempted is not None and now - attempted < RETRY_AFTER


def _translate_article(item, now, deadline):
    if time.monotonic() >= deadline:
        return 'skipped'
    if item.get('translation_revision') != TRANSLATION_REVISION:
        for key in ('title_zh', 'title_zh_for', 'summary_zh', 'summary_zh_for', 'translation_attempted_at'):
            item.pop(key, None)
        item['translation_revision'] = TRANSLATION_REVISION
    needs_title = not item.get('title_zh')
    needs_summary = bool(item.get('summary')) and not item.get('summary_zh')
    if (not (needs_title or needs_summary) or _translation_is_current(item, now)
            or time.monotonic() >= deadline):
        return 'skipped'
    try:
        if needs_title:
            translated = translate_text(item.get('title'))
            if translated:
                item['title_zh'] = translated
                item['title_zh_for'] = item['title']
        if needs_summary and time.monotonic() < deadline:
            translated = translate_text(item.get('summary'))
            if translated:
                item['summary_zh'] = translated
                item['summary_zh_for'] = item['summary']
        item['translation_attempted_at'] = now.isoformat()
        return 'translated' if item.get('title_zh') else 'fallback'
    except Exception as error:
        item['translation_attempted_at'] = now.isoformat()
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
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(_translate_article, item, now, deadline) for item in candidates]
        for future in as_completed(futures):
            counts[future.result()] += 1
    if counts['translated'] or counts['fallback']:
        print(f"Chinese translations: {counts['translated']} translated, {counts['fallback']} using original text")
    return counts['translated']
