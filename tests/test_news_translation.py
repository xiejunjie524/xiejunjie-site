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

    def test_failure_keeps_successful_title_and_retries_missing_summary_after_one_day(self):
        item = story()
        with patch.object(translations, 'translate_text', side_effect=['新的语音模型', TimeoutError()]):
            translations.translate_current_articles([item], NOW)
        self.assertEqual(item['title_zh'], '新的语音模型')
        self.assertNotIn('summary_zh', item)
        with patch.object(translations, 'translate_text', return_value='音频转录更新。') as translate:
            translations.translate_current_articles([item], NOW + timedelta(hours=6))
            translate.assert_not_called()
            translations.translate_current_articles([item], NOW + timedelta(days=1))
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
                with patch.object(translations, 'urlopen', return_value=response), patch.object(translations, 'REQUEST_INTERVAL', 0):
                    self.assertEqual(translations.translate_text('New voice model'), expected)

    def test_keeps_product_names_and_expands_ambiguous_technical_acronyms(self):
        response = io.BytesIO(json.dumps([[['__NT0__ 帮助大语言模型与 __NT1__ 协作。']]]).encode('utf-8'))
        with patch.object(translations, 'urlopen', return_value=response) as request:
            text = translations.translate_text('Gemini helps LLMs work with Omniverse.')
        self.assertEqual(text, 'Gemini 帮助大语言模型与 Omniverse 协作。')
        submitted = parse_qs(urlsplit(request.call_args.args[0].full_url).query)['q'][0]
        self.assertIn('large language models', submitted)
        self.assertNotIn('LLMs', submitted)

    def test_missing_product_name_marker_is_rejected(self):
        response = io.BytesIO(json.dumps([[['双子座的新闻']]]).encode('utf-8'))
        with patch.object(translations, 'urlopen', return_value=response):
            self.assertEqual(translations.translate_text('News about Gemini'), '')

    def test_financial_shorthand_keeps_the_named_person_and_stock_gains(self):
        response = io.BytesIO(json.dumps([[['英伟达的股票完全回吐了黄仁勋推动的涨幅']]]).encode('utf-8'))
        with patch.object(translations, 'urlopen', return_value=response) as request:
            result = translations.translate_text('Nvidia’s stock gives back its Huang bump entirely')
        self.assertIn('黄仁勋', result)
        submitted = parse_qs(urlsplit(request.call_args.args[0].full_url).query)['q'][0]
        self.assertIn('Jensen Huang-driven gains', submitted)


if __name__ == '__main__':
    unittest.main()
