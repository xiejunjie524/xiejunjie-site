import io
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scripts import news_translation as translations


NOW = datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)


def story(**changes):
    return dict(title='New voice model', summary='An audio transcription update.',
                source_id='openai', lang='en', **changes)


class TranslationTests(unittest.TestCase):
    def setUp(self):
        self.interval = patch.object(translations, 'REQUEST_INTERVAL', 0)
        self.google_retry = patch.object(translations, '_google_retry_at', 0.0)
        self.request_time = patch.object(translations, '_next_request_at', 0.0)
        for setting in (self.interval, self.google_retry, self.request_time):
            setting.start()
            self.addCleanup(setting.stop)

    def test_caches_translations_without_replacing_source_text(self):
        item = story()
        with patch.object(translations, 'translate_text', side_effect=['新的语音模型', '音频转录更新。']) as translate:
            self.assertEqual(translations.translate_current_articles([item], NOW), 1)
            translations.translate_current_articles([item], NOW + timedelta(days=2))
        self.assertEqual(translate.call_count, 2)
        self.assertEqual(item['title'], 'New voice model')
        self.assertEqual(item['summary'], 'An audio transcription update.')
        self.assertEqual(item['title_zh'], '新的语音模型')
        self.assertEqual(item['summary_zh'], '音频转录更新。')
        self.assertEqual(item['title_zh_for'], item['title'])
        self.assertEqual(item['summary_zh_for'], item['summary'])

    def test_failure_keeps_successful_title_and_retries_missing_summary_after_six_hours(self):
        item = story()
        with patch.object(translations, 'translate_text', side_effect=['新的语音模型', TimeoutError()]):
            translations.translate_current_articles([item], NOW)
        self.assertEqual(item['title_zh'], '新的语音模型')
        self.assertNotIn('summary_zh', item)
        with patch.object(translations, 'translate_text', return_value='音频转录更新。') as translate:
            translations.translate_current_articles([item], NOW + timedelta(hours=1))
            translate.assert_not_called()
            translations.translate_current_articles([item], NOW + timedelta(hours=6))
            translate.assert_called_once_with(item['summary'])
        self.assertEqual(item['summary_zh'], '音频转录更新。')

    def test_revision_change_replaces_stale_translations_even_inside_retry_window(self):
        item = story(title_zh='旧标题', title_zh_for='New voice model',
                     summary_zh='旧摘要', summary_zh_for='An audio transcription update.',
                     translation_attempted_at=NOW.isoformat(), translation_revision=1)
        with patch.object(translations, 'translate_text', side_effect=['新的语音模型', '音频转录更新。']):
            translations.translate_current_articles([item], NOW + timedelta(hours=1))
        self.assertEqual(item['translation_revision'], translations.TRANSLATION_REVISION)
        self.assertEqual(item['title_zh'], '新的语音模型')
        self.assertEqual(item['summary_zh'], '音频转录更新。')

    def test_revision_failure_keeps_existing_translations_until_replacement_succeeds(self):
        item = story(title_zh='已有标题', title_zh_for='New voice model',
                     summary_zh='已有摘要', summary_zh_for='An audio transcription update.',
                     translation_revision=1)
        with patch.object(translations, 'translate_text', side_effect=TimeoutError()):
            translations.translate_current_articles([item], NOW)
        self.assertEqual(item['title_zh'], '已有标题')
        self.assertEqual(item['summary_zh'], '已有摘要')
        self.assertEqual(item['translation_revision'], 1)
        with patch.object(translations, 'translate_text') as translate:
            translations.translate_current_articles([item], NOW + timedelta(hours=1))
            translate.assert_not_called()

    def test_skips_chinese_items_and_does_not_invent_a_missing_excerpt(self):
        chinese = dict(story(), lang='zh')
        no_excerpt = dict(story(), summary='')
        with patch.object(translations, 'translate_text', return_value='新的语音模型') as translate:
            translations.translate_current_articles([chinese, no_excerpt], NOW)
        translate.assert_called_once_with(no_excerpt['title'])
        self.assertNotIn('title_zh', chinese)
        self.assertNotIn('summary_zh', no_excerpt)

    def test_exhausted_run_budget_defers_work_without_caching_failure(self):
        item = story()
        with patch.object(translations, 'RUN_BUDGET_SECONDS', 0), patch.object(translations, 'translate_text') as translate:
            translations.translate_current_articles([item], NOW)
        translate.assert_not_called()
        self.assertNotIn('translation_attempted_at', item)

    def test_parser_joins_segments_and_rejects_missing_or_untranslated_responses(self):
        for payload, expected in [
            ([[['新的', 'New'], ['语音模型', 'voice model']]], '新的语音模型'),
            ([[['New voice model', 'New voice model']]], ''),
            ([None], ''),
            ({'error': 'unavailable'}, ''),
        ]:
            with self.subTest(payload=payload):
                response = io.BytesIO(json.dumps(payload).encode('utf-8'))
                with patch.object(translations, 'urlopen', return_value=response), patch.object(translations, 'translate_mymemory', return_value=''), patch.object(translations, 'REQUEST_INTERVAL', 0):
                    self.assertEqual(translations.translate_text('New voice model'), expected)

    def test_keeps_product_names_and_expands_ambiguous_technical_acronyms(self):
        response = io.BytesIO(json.dumps([[['__NT0__ 帮助大语言模型与 __NT1__ 协作。']]]).encode('utf-8'))
        with patch.object(translations, 'urlopen', return_value=response) as request, patch.object(translations, 'REQUEST_INTERVAL', 0):
            text = translations.translate_text('Gemini helps LLMs work with Omniverse.')
        self.assertEqual(text, 'Gemini 帮助大语言模型与 Omniverse 协作。')
        submitted = parse_qs(urlsplit(request.call_args.args[0].full_url).query)['q'][0]
        self.assertIn('large language models', submitted)
        self.assertNotIn('LLMs', submitted)

    def test_missing_product_name_marker_is_rejected(self):
        response = io.BytesIO(json.dumps([[['双子座的新闻']]]).encode('utf-8'))
        with patch.object(translations, 'urlopen', return_value=response), patch.object(translations, 'translate_mymemory', return_value=''):
            self.assertEqual(translations.translate_text('News about Gemini'), '')

    def test_financial_shorthand_keeps_the_named_person_and_stock_gains(self):
        response = io.BytesIO(json.dumps([[['英伟达的股票完全回吐了黄仁勋推动的涨幅']]]).encode('utf-8'))
        with patch.object(translations, 'urlopen', return_value=response) as request, patch.object(translations, 'REQUEST_INTERVAL', 0):
            result = translations.translate_text('Nvidia shares erase their Huang bump')
        self.assertIn('黄仁勋', result)
        submitted = parse_qs(urlsplit(request.call_args.args[0].full_url).query)['q'][0]
        self.assertIn('Jensen Huang-driven gains', submitted)

    def test_verified_financial_headline_uses_the_curated_translation_offline(self):
        with patch.object(translations, 'urlopen') as request:
            translated = translations.translate_text('Nvidia’s stock gives back its Huang bump entirely')
        self.assertEqual(translated, '英伟达股价完全回吐了黄仁勋带来的涨幅')
        request.assert_not_called()

    def test_retry_after_partial_revision_does_not_repeat_successful_title(self):
        item = story(title_zh='已有标题', summary_zh='已有摘要', translation_revision=1)
        with patch.object(translations, 'translate_text', side_effect=['新的语音模型', TimeoutError()]):
            translations.translate_current_articles([item], NOW)
        self.assertEqual(item['title_zh_revision'], translations.TRANSLATION_REVISION)
        self.assertEqual(item['summary_zh'], '已有摘要')
        with patch.object(translations, 'translate_text', return_value='音频转录更新。') as translate:
            translations.translate_current_articles([item], NOW + timedelta(hours=6))
        translate.assert_called_once_with(item['summary'])
        self.assertEqual(item['translation_revision'], translations.TRANSLATION_REVISION)

    def test_uses_mymemory_when_google_translation_is_unavailable(self):
        from urllib.error import HTTPError
        error = HTTPError('https://translate.googleapis.com', 429, 'Too Many Requests', {}, None)
        with patch.object(translations, 'urlopen', side_effect=error), patch.object(
            translations, 'translate_mymemory', return_value='英伟达更新'
        ) as fallback, patch.object(translations, 'REQUEST_INTERVAL', 0):
            self.assertEqual(translations.translate_text('A source headline'), '英伟达更新')
        fallback.assert_called_once_with('A source headline', timeout=8)

    def test_rate_limited_provider_is_skipped_for_remaining_items(self):
        from urllib.error import HTTPError
        error = HTTPError('https://translate.googleapis.com', 429, 'Too Many Requests', {}, None)
        with patch.object(translations, 'urlopen', side_effect=error) as request, patch.object(
            translations, 'translate_mymemory', return_value='来源的中文标题'
        ) as fallback:
            translations.translate_text('First headline')
            translations.translate_text('Second headline')
        self.assertEqual(request.call_count, 1)
        self.assertEqual(fallback.call_count, 2)

    def test_fallback_also_preserves_product_names(self):
        with patch.object(translations, '_google_retry_at', float('inf')), patch.object(
            translations, 'translate_mymemory', return_value='__NT0__ 推出新的产品'
        ):
            self.assertEqual(translations.translate_text('Gemini launches a new product'), 'Gemini 推出新的产品')

    def test_fallback_rejects_quota_messages_and_decodes_escaped_text(self):
        for payload, expected in [
            ({'responseStatus': 200, 'quotaFinished': False, 'responseData': {'translatedText': '新的模型 &amp; 工具'}}, '新的模型 & 工具'),
            ({'responseStatus': 200, 'quotaFinished': True, 'responseData': {'translatedText': '已用完额度'}}, ''),
            ({'responseStatus': 429, 'responseData': {'translatedText': '请稍后再试'}}, ''),
        ]:
            with self.subTest(payload=payload), patch.object(translations, 'urlopen', return_value=io.BytesIO(json.dumps(payload).encode('utf-8'))):
                self.assertEqual(translations.translate_mymemory('New model & tools'), expected)


if __name__ == '__main__':
    unittest.main()
