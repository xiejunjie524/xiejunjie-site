const test = require('node:test');
const assert = require('node:assert/strict');
const search = require('../search-core.js');
const now = Date.parse('2026-12-03T06:00:00Z');
const items = [
  { slug: 'agent', title: 'A new open-source AI agent', source: 'GitHub Blog', source_id: 'github', lang: 'en', category: 'developers', published_at: '2026-12-03T04:00:00Z', summary: 'New developer workflow.' },
  { slug: 'robot', title: '英伟达机器人模型', source: 'IT之家', source_id: 'ithome', lang: 'zh', category: 'hardware', published_at: '2026-12-02T06:00:00Z', summary: '机器人更新' },
  { slug: 'old', title: 'An old NVIDIA research result', source: '历史来源', source_id: 'archive', lang: 'en', category: 'research', published_at: '2026-06-01T00:00:00Z', summary: 'Agent development history.' },
];
test('search covers older archive records', () => assert.equal(search.filter(items, { query: 'NVIDIA research' })[0].slug, 'old'));
test('Chinese and English source aliases match both scripts', () => assert.equal(search.filter(items, { query: '英伟达' }).length, 2));
test('AI agent phrase matches Chinese and English variants', () => assert.equal(search.filter(items, { query: '智能体' }).length, 2));
test('language and source filters compose', () => assert.deepEqual(search.filter(items, { language: 'zh', source: 'ithome' }).map((x) => x.slug), ['robot']));
test('date boundaries include exactly 24 hours', () => assert.equal(search.filter(items, { period: '24h', now }).length, 2));
test('invalid or future dates are excluded from date ranges', () => assert.equal(search.filter([{ ...items[0], published_at: 'invalid' }, { ...items[0], published_at: '2027-01-01T00:00:00Z' }], { period: '7d', now }).length, 0));
test('collection time is used when source date is absent', () => assert.equal(search.filter([{ ...items[0], published_at: null, first_seen: '2026-12-03T05:00:00Z' }], { period: '24h', now }).length, 1));
test('titles rank above summary-only matches', () => assert.equal(search.filter(items, { query: 'agent' })[0].slug, 'agent'));
test('translation and original both remain searchable under the original language', () => {
  const bilingual = [{ ...items[0], title_zh: '新的开源编程智能体', summary_zh: '全新的软件开发流程。' }];
  for (const query of ['编程', 'open-source', '开发流程', 'developer workflow']) {
    assert.equal(search.filter(bilingual, { query, language: 'en' })[0].slug, 'agent');
  }
  assert.equal(search.filter(bilingual, { language: 'zh' }).length, 0);
});
test('oldest sorting is chronological', () => assert.equal(search.filter(items, { sort: 'oldest' })[0].slug, 'old'));
test('category filtering excludes other topics', () => assert.equal(search.filter(items, { category: 'hardware' }).length, 1));
test('malicious query remains literal data', () => assert.equal(search.filter(items, { query: '<script>alert(1)</script>' }).length, 0));
test('highlight segments preserve the original string', () => { const text = '<img src=x> NVIDIA'; const segments = search.highlight(text, '英伟达'); assert.equal(segments.map((x) => x.text).join(''), text); assert.equal(segments.filter((x) => x.marked)[0].text, 'NVIDIA'); });
test('overlapping highlights are merged', () => assert.equal(search.highlight('AI agents', '智能体').filter((x) => x.marked).length, 1));
test('empty queries preserve content', () => assert.deepEqual(search.highlight('A title', ''), [{ text: 'A title', marked: false }]));
test('article paths are clean and reject unsafe slugs', () => { assert.equal(search.articlePath('old-article'), '/articles/old-article'); assert.equal(search.articlePath('../private'), ''); });
test('automotive and digital categories are searchable in Chinese', () => {
  const expanded = [
    { ...items[0], slug: 'ev', title: 'Tesla introduces a new electric vehicle', category: 'automotive' },
    { ...items[0], slug: 'phone', title: 'Apple smartphone launch', category: 'digital' },
    { ...items[0], slug: 'science', title: 'A new quantum breakthrough', category: 'technology' },
  ];
  assert.deepEqual(search.filter(expanded, { query: '汽车' }).map(x => x.slug), ['ev']);
  assert.deepEqual(search.filter(expanded, { query: '手机' }).map(x => x.slug), ['phone']);
  assert.deepEqual(search.filter(expanded, { category: 'technology' }).map(x => x.slug), ['science']);
});
