(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.FrontierSearch = api;
})(globalThis, () => {
  'use strict';
  const labels = { automotive: '汽车与出行', digital: '数码与消费', research: '大模型与研究', products: 'AI 产品', developers: '开发者工具', hardware: '智能硬件', industry: '产业与政策', technology: '科技前沿' };
  const synonyms = [
    ['英伟达', 'nvidia'], ['谷歌', 'google'], ['微软', 'microsoft'],
    ['人工智能', 'ai', 'artificial intelligence'], ['智能体', 'agent', 'agents', 'ai agent', 'ai agents'],
    ['机器人', 'robot', 'robots', 'robotics', 'humanoid'], ['大模型', 'llm', 'llms', 'language model'],
    ['开源', 'open source', 'open-source'], ['深度求索', 'deepseek'],
    ['汽车', 'automotive', 'car', 'cars', 'vehicle', 'vehicles'], ['电动车', 'ev', 'electric vehicle', 'electric car'],
    ['手机', 'smartphone', 'smartphones', 'phone'], ['数码', 'digital', 'consumer electronics'],
    ['特斯拉', 'tesla'], ['比亚迪', 'byd'], ['苹果', 'apple'], ['三星', 'samsung'],
  ];
  const normalize = (value) => String(value || '').normalize('NFKC').toLocaleLowerCase().replace(/\s+/gu, ' ').trim();
  const dateOf = (item) => {
    const result = Date.parse(item.published_at || item.first_seen || '');
    return Number.isFinite(result) ? result : 0;
  };
  const queryGroups = (query) => {
    const text = normalize(query);
    if (!text) return [];
    const phrase = synonyms.find((group) => group.includes(text));
    return phrase ? [phrase] : text.split(' ').slice(0, 12).map((term) => synonyms.find((group) => group.includes(term)) || [term]);
  };
  const fields = (item) => ({
    title: normalize([item.title, item.title_zh].filter(Boolean).join(' ')), source: normalize(item.source),
    category: normalize(labels[item.category]), summary: normalize([item.summary, item.summary_zh].filter(Boolean).join(' ')),
  });
  function score(item, groups, query = '') {
    const text = fields(item);
    let result = 0;
    for (const alternatives of groups) {
      let best = 0;
      for (const term of alternatives) {
        if (text.title.includes(term)) best = Math.max(best, 12);
        if (text.source.includes(term)) best = Math.max(best, 8);
        if (text.category.includes(term)) best = Math.max(best, 4);
        if (text.summary.includes(term)) best = Math.max(best, 2);
      }
      if (!best) return 0;
      result += best;
    }
    if (query && text.title.includes(normalize(query))) result += 15;
    return result || 1;
  }
  function filter(items, options = {}) {
    const groups = queryGroups(options.query);
    const now = options.now || Date.now();
    const duration = { '24h': 86400000, '7d': 604800000, '30d': 2592000000 }[options.period];
    const matches = [];
    for (const item of items) {
      if (options.category && options.category !== 'all' && item.category !== options.category) continue;
      if (options.source && options.source !== 'all' && item.source_id !== options.source) continue;
      if (options.language && options.language !== 'all' && item.lang !== options.language) continue;
      const date = dateOf(item);
      if (duration && (!date || now - date > duration || date - now > 300000)) continue;
      const relevance = score(item, groups, options.query);
      if (relevance) matches.push({ item, relevance, date });
    }
    const sort = options.sort || (groups.length ? 'relevance' : 'newest');
    matches.sort((a, b) => {
      if (sort === 'oldest') return a.date - b.date || a.item.slug.localeCompare(b.item.slug);
      if (sort === 'relevance') return b.relevance - a.relevance || b.date - a.date;
      return b.date - a.date || a.item.slug.localeCompare(b.item.slug);
    });
    return matches.map((match) => match.item);
  }
  function highlight(text, query) {
    const original = String(text || '');
    const lower = original.toLocaleLowerCase();
    const terms = Array.from(new Set(queryGroups(query).flat())).sort((a, b) => b.length - a.length);
    const ranges = [];
    for (const term of terms) {
      let index = lower.indexOf(term);
      while (index !== -1) {
        ranges.push([index, index + term.length]);
        index = lower.indexOf(term, index + Math.max(1, term.length));
      }
    }
    ranges.sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const range of ranges) {
      const last = merged[merged.length - 1];
      if (last && range[0] <= last[1]) last[1] = Math.max(last[1], range[1]);
      else merged.push(range.slice());
    }
    const segments = [];
    let cursor = 0;
    for (const [start, end] of merged) {
      if (start > cursor) segments.push({ text: original.slice(cursor, start), marked: false });
      segments.push({ text: original.slice(start, end), marked: true });
      cursor = end;
    }
    if (cursor < original.length) segments.push({ text: original.slice(cursor), marked: false });
    return segments.length ? segments : [{ text: original, marked: false }];
  }
  const articlePath = (slug) => /^[a-zA-Z0-9_-]+$/.test(slug || '') ? `/articles/${slug}` : '';
  return { labels, normalize, dateOf, queryGroups, score, filter, highlight, articlePath };
});
