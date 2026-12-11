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

;
(() => {
  'use strict';
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const Search = window.FrontierSearch;
  const displayTitle = (item) => item.title_zh || item.title;
  const displaySummary = (item) => item.summary_zh || item.summary || '';
  const storageKey = 'frontier-reading-list-v1';
  const safeStorage = {
    get(key) { try { return localStorage.getItem(key); } catch { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); return true; } catch { return false; } },
  };
  const readSaved = () => {
    try {
      const parsed = JSON.parse(safeStorage.get(storageKey) || '[]');
      return Array.isArray(parsed) ? parsed.filter((value) => typeof value === 'string').slice(0, 1000) : [];
    } catch { return []; }
  };
  let saved = readSaved();
  let toastTimer;
  function toast(message) {
    const target = $('#toast');
    if (!target) return;
    clearTimeout(toastTimer);
    target.textContent = message;
    target.hidden = false;
    toastTimer = setTimeout(() => { target.hidden = true; }, 2600);
  }
  function syncSaved() {
    $$('[data-save]').forEach((button) => {
      const active = saved.includes(button.dataset.save);
      button.setAttribute('aria-pressed', String(active));
      button.setAttribute('aria-label', active ? '取消收藏这条资讯' : '收藏这条资讯');
      button.title = active ? '取消收藏' : '稍后读';
    });
    const count = $('#saved-count');
    if (count) {
      count.textContent = saved.length > 99 ? '99+' : String(saved.length);
      count.hidden = saved.length === 0;
    }
  }
  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-save]');
    if (!button) return;
    const slug = button.dataset.save;
    const active = saved.includes(slug);
    const updated = active ? saved.filter((value) => value !== slug) : [slug, ...saved];
    if (!safeStorage.set(storageKey, JSON.stringify(updated))) {
      toast('浏览器当前无法保存收藏');
      return;
    }
    saved = updated;
    syncSaved();
    document.dispatchEvent(new Event('readinglistchange'));
    toast(active ? '已移出稍后读' : '已加入稍后读');
  });
  window.addEventListener('storage', (event) => {
    if (event.key === storageKey) {
      saved = readSaved();
      syncSaved();
      document.dispatchEvent(new Event('readinglistchange'));
    }
  });
  syncSaved();

  const themeButton = $('#theme-toggle');
  function setTheme(theme) {
    document.documentElement.dataset.theme = theme;
    if (themeButton) {
      const label = theme === 'dark' ? '切换浅色模式' : '切换深色模式';
      themeButton.setAttribute('aria-label', label);
      themeButton.title = label;
    }
  }
  setTheme(safeStorage.get('frontier-theme') === 'dark' ? 'dark' : 'light');
  themeButton?.addEventListener('click', () => {
    const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    setTheme(theme);
    safeStorage.set('frontier-theme', theme);
  });
  const searchToggle = $('#search-toggle');
  const searchPanel = $('#header-search');
  function closeSearch() {
    if (!searchPanel) return;
    searchPanel.hidden = true;
    searchToggle?.setAttribute('aria-expanded', 'false');
  }
  searchToggle?.addEventListener('click', () => {
    const open = searchPanel.hidden;
    searchPanel.hidden = !open;
    searchToggle.setAttribute('aria-expanded', String(open));
    if (open) $('#global-query')?.focus();
  });
  const menuToggle = $('#menu-toggle');
  const navigation = $('#main-nav');
  function setMenuOpen(open) {
    if (!menuToggle || !navigation) return;
    navigation.classList.toggle('mobile-open', open);
    menuToggle.setAttribute('aria-expanded', String(open));
    const label = open ? '关闭导航' : '打开导航';
    menuToggle.setAttribute('aria-label', label);
    menuToggle.title = label;
    menuToggle.replaceChildren(svgIcon(open ? 'x' : 'menu'));
  }
  menuToggle?.addEventListener('click', () => {
    setMenuOpen(menuToggle.getAttribute('aria-expanded') !== 'true');
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      const hadFocus = searchPanel?.contains(document.activeElement);
      const menuWasOpen = navigation?.classList.contains('mobile-open');
      closeSearch();
      if (hadFocus) searchToggle?.focus();
      if (menuWasOpen) {
        setMenuOpen(false);
        menuToggle.focus();
      }
    }
  });
  document.addEventListener('pointerdown', (event) => {
    if (navigation?.classList.contains('mobile-open')
      && !navigation.contains(event.target) && !menuToggle?.contains(event.target)) {
      setMenuOpen(false);
    }
  });

  async function copy(value) {
    try {
      await navigator.clipboard.writeText(value);
      toast('已复制');
    } catch {
      const field = document.createElement('textarea');
      field.value = value;
      field.className = 'sr-only';
      document.body.appendChild(field);
      field.select();
      let copied = false;
      try { copied = document.execCommand('copy'); } catch { /* Clipboard access may be restricted. */ }
      field.remove();
      toast(copied ? '已复制' : '复制失败，请稍后重试');
    }
  }
  $$('[data-copy]').forEach((button) => button.addEventListener('click', () => copy(button.dataset.copy)));
  $('#share-article')?.addEventListener('click', async () => {
    const url = $('link[rel="canonical"]')?.href || location.href;
    if (navigator.share) {
      try { await navigator.share({ title: document.title, url }); } catch (error) {
        if (error.name !== 'AbortError') await copy(url);
      }
    } else await copy(url);
  });

  let catalogPromise;
  let catalog;
  async function loadCatalog() {
    if (catalog) return catalog;
    if (!catalogPromise) {
      catalogPromise = fetch(document.body.dataset.indexUrl || '/data/search.json').then((response) => {
        if (!response.ok) throw new Error('catalog unavailable');
        return response.json();
      }).then((data) => {
        if (!Array.isArray(data)) throw new Error('invalid catalog');
        catalog = data.filter((item) => Search.articlePath(item.slug) && typeof item.title === 'string');
        return catalog;
      });
    }
    try { return await catalogPromise; } catch (error) { catalogPromise = null; throw error; }
  }
  function element(tag, className, text) {
    const result = document.createElement(tag);
    if (className) result.className = className;
    if (text) result.textContent = text;
    return result;
  }
  function svgIcon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', `/assets/icons.svg#${name}`);
    svg.appendChild(use);
    return svg;
  }
  function highlight(target, text, query) {
    const nodes = Search.highlight(text, query).map((segment) => segment.marked
      ? element('mark', '', segment.text) : document.createTextNode(segment.text));
    target.replaceChildren(...nodes);
  }
  function createStoryRow(item) {
    const href = Search.articlePath(item.slug);
    const row = element('article', 'story-item story-row text-story');
    row.dataset.slug = item.slug;
    row.dataset.category = item.category;
    row.dataset.source = item.source_id;
    row.dataset.lang = item.lang;
    row.dataset.date = String(Search.dateOf(item) / 1000);
    const content = element('div', 'story-content');
    const meta = element('div', 'story-meta');
    meta.append(element('span', 'category-label', Search.labels[item.category] || '历史收录'), element('span', '', item.source));
    if (item.lang === 'en') {
      const language = element('span', 'language', 'EN');
      language.title = item.title_zh ? '英文来源 · 中文为机器翻译' : '英文来源';
      meta.appendChild(language);
    }
    const value = item.published_at || item.first_seen;
    if (Search.dateOf(item)) {
      const time = element('time', '', (item.published_at ? '' : '收录 ') + new Intl.DateTimeFormat('zh-CN', {
        timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
      }).format(new Date(value)));
      time.dateTime = value;
      meta.appendChild(time);
    }
    const heading = element('h3');
    const link = element('a', '', displayTitle(item));
    link.href = href;
    if (item.lang === 'en' && !item.title_zh) link.lang = 'en';
    heading.appendChild(link);
    const bottom = element('div', 'story-bottom');
    const read = element('a', 'read-link', item.legacy ? '历史条目' : '查看摘要');
    read.href = href;
    const save = element('button', 'icon-button bookmark-button');
    save.type = 'button';
    save.dataset.save = item.slug;
    save.appendChild(svgIcon('bookmark'));
    bottom.append(read, save);
    content.append(meta, heading);
    if (displaySummary(item)) {
      const summary = element('p', 'story-summary', displaySummary(item));
      summary.lang = item.summary_zh || item.lang === 'zh' ? 'zh-CN' : 'en';
      content.appendChild(summary);
    }
    content.appendChild(bottom);
    if (/^\/assets\/news\/[a-z0-9-]+\.webp$/i.test(item.image || '')) {
      const visual = element('a', 'story-visual');
      visual.href = href;
      visual.tabIndex = -1;
      visual.setAttribute('aria-hidden', 'true');
      const image = element('img', 'story-image');
      image.src = item.image;
      const variants = (Array.isArray(item.image_variants) ? item.image_variants : []).filter(variant =>
        /^\/assets\/news\/[a-z0-9-]+\.webp$/i.test(variant.src || '') && Number.isInteger(variant.width) && variant.width > 0);
      if (variants.length) {
        image.srcset = variants.map(variant => `${variant.src} ${variant.width}w`).join(', ');
        image.sizes = '(max-width: 640px) 102px, (max-width: 1150px) 155px, 190px';
      }
      image.alt = '';
      image.width = 960;
      image.height = 600;
      image.loading = 'lazy';
      image.decoding = 'async';
      visual.appendChild(image);
      row.appendChild(visual);
      row.classList.replace('text-story', 'has-image');
    }
    row.appendChild(content);
    return row;
  }

  const list = $('#filterable-stories');
  if (list) {
    const originalRows = $$('.story-item', list);
    const rows = new Map(originalRows.map((row) => [row.dataset.slug, row]));
    const recent = originalRows.map((row) => ({
      slug: row.dataset.slug,
      title: row.dataset.originalTitle || $('h3 a', row).textContent,
      title_zh: row.dataset.originalTitle ? $('h3 a', row).textContent : '',
      summary: row.dataset.originalSummary || $('.story-summary', row)?.textContent || '',
      summary_zh: row.dataset.originalSummary ? $('.story-summary', row)?.textContent : '',
      source: $$('.story-meta > span', row).find((span) => !span.classList.contains('category-label') && !span.classList.contains('language'))?.textContent || '',
      source_id: row.dataset.source, category: row.dataset.category, lang: row.dataset.lang,
      published_at: $('time', row)?.dateTime || new Date(Number(row.dataset.date) * 1000).toISOString(), legacy: false,
    }));
    const queryInput = $('#news-query');
    const sourceSelect = $('#source-filter');
    const sortSelect = $('#sort-filter');
    const languageSelect = $('#language-filter');
    const periodSelect = $('#period-filter');
    const tabs = $$('.filter-tab');
    const scopeButtons = $$('[data-search-scope]');
    const more = $('#load-more');
    let category = 'all';
    let scope = 'recent';
    let visible = 12;
    let generation = 0;

    function validSelect(control, value, fallback) {
      control.value = Array.from(control.options).some((option) => option.value === value) ? value : fallback;
    }
    function readLocation() {
      const params = new URLSearchParams(location.search);
      queryInput.value = (params.get('q') || '').slice(0, 120);
      const desiredCategory = params.get('category') || 'all';
      category = tabs.some((tab) => tab.dataset.filter === desiredCategory) ? desiredCategory : 'all';
      validSelect(sourceSelect, params.get('source'), 'all');
      validSelect(languageSelect, params.get('lang'), 'all');
      validSelect(periodSelect, params.get('period'), 'all');
      validSelect(sortSelect, params.get('sort'), queryInput.value ? 'relevance' : 'newest');
      scope = params.get('scope') === 'recent' ? 'recent' : (params.get('scope') === 'all' || queryInput.value || sourceSelect.value === 'archive' ? 'all' : 'recent');
    }
    function updateURL(mode) {
      const params = new URLSearchParams();
      const query = queryInput.value.trim();
      if (query) params.set('q', query);
      if (category !== 'all') params.set('category', category);
      if (sourceSelect.value !== 'all') params.set('source', sourceSelect.value);
      if (languageSelect.value !== 'all') params.set('lang', languageSelect.value);
      if (periodSelect.value !== 'all') params.set('period', periodSelect.value);
      if (sortSelect.value !== (query ? 'relevance' : 'newest')) params.set('sort', sortSelect.value);
      if (scope === 'all' && !query) params.set('scope', 'all');
      if (scope === 'recent' && query) params.set('scope', 'recent');
      const url = location.pathname + (params.size ? `?${params}` : '');
      if (url !== location.pathname + location.search) history[mode === 'push' ? 'pushState' : 'replaceState'](null, '', url);
    }
    async function applyFilters(historyMode = 'replace') {
      const run = ++generation;
      const query = queryInput.value.trim();
      if (sourceSelect.value === 'archive') scope = 'all';
      if (historyMode !== 'none') updateURL(historyMode);
      let pool = recent;
      let indexFailed = false;
      list.setAttribute('aria-busy', 'true');
      $('#result-count').textContent = scope === 'all' && !catalog ? '正在检索全站收录…' : '正在筛选…';
      if (scope === 'all') {
        try { pool = await loadCatalog(); } catch {
          indexFailed = true;
          if (run === generation) toast('往期索引暂不可用，当前结果仅含最近资讯');
        }
      }
      if (run !== generation) return;
      const options = { query, category, source: sourceSelect.value, language: languageSelect.value, period: periodSelect.value, sort: sortSelect.value };
      const matching = Search.filter(pool, options);
      const candidates = Search.filter(pool, { ...options, category: 'all' });
      const fragment = document.createDocumentFragment();
      for (const item of matching.slice(0, visible)) {
        let row = rows.get(item.slug);
        if (!row) { row = createStoryRow(item); rows.set(item.slug, row); }
        row.hidden = false;
        const link = $('h3 a', row);
        highlight(link, displayTitle(item), query);
        link.lang = item.lang === 'en' && !item.title_zh ? 'en' : 'zh-CN';
        const summary = $('.story-summary', row);
        if (summary) highlight(summary, displaySummary(item), query);
        fragment.appendChild(row);
      }
      list.replaceChildren(fragment);
      tabs.forEach((tab) => {
        const active = tab.dataset.filter === category;
        tab.classList.toggle('active', active);
        if (active) tab.setAttribute('aria-current', 'true');
        else tab.removeAttribute('aria-current');
        $('span', tab).textContent = String(tab.dataset.filter === 'all' ? candidates.length : candidates.filter((item) => item.category === tab.dataset.filter).length);
      });
      scopeButtons.forEach((button) => button.setAttribute('aria-pressed', String(button.dataset.searchScope === scope)));
      $$('#main-nav a').forEach((link) => {
        const url = new URL(link.href);
        if (['/news', '/news.html'].includes(url.pathname)) {
          const active = (url.searchParams.get('category') || 'all') === category;
          if (active) link.setAttribute('aria-current', 'page');
          else link.removeAttribute('aria-current');
        }
      });
      const result = `共 ${matching.length} 条资讯`;
      $('#result-count').textContent = indexFailed ? `${result} · 往期索引暂不可用` : `${result} · ${scope === 'all' ? '全站收录' : '最近资讯'}`;
      $('#news-empty').hidden = matching.length > 0;
      $('#search-warning').hidden = !indexFailed;
      $('#clear-active-filters').hidden = !(query || category !== 'all' || scope !== 'recent' || sourceSelect.value !== 'all' || languageSelect.value !== 'all' || periodSelect.value !== 'all' || sortSelect.value !== 'newest');
      more.hidden = matching.length <= visible;
      list.setAttribute('aria-busy', 'false');
      syncSaved();
    }
    function resetPage(mode = 'replace') { visible = 12; return applyFilters(mode); }
    tabs.forEach((tab) => tab.addEventListener('click', (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      category = tab.dataset.filter;
      resetPage('push');
    }));
    $('#news-search').addEventListener('submit', (event) => { event.preventDefault(); if (queryInput.value.trim()) scope = 'all'; resetPage(); });
    queryInput.addEventListener('input', () => {
      scope = queryInput.value.trim() ? 'all' : 'recent';
      if (queryInput.value.trim() && sortSelect.value === 'newest') sortSelect.value = 'relevance';
      if (!queryInput.value.trim() && sortSelect.value === 'relevance') sortSelect.value = 'newest';
      resetPage();
    });
    [sourceSelect, sortSelect, languageSelect, periodSelect].forEach((control) => control.addEventListener('change', () => resetPage()));
    scopeButtons.forEach((button) => button.addEventListener('click', () => { scope = button.dataset.searchScope; resetPage('push'); }));
    $$('[data-topic-query]').forEach((link) => link.addEventListener('click', (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      queryInput.value = link.dataset.topicQuery;
      category = 'all'; scope = 'all';
      [sourceSelect, languageSelect, periodSelect].forEach((control) => { control.value = 'all'; });
      sortSelect.value = 'relevance';
      resetPage('push');
    }));
    more.addEventListener('click', () => { visible += 12; applyFilters('none'); });
    $('#retry-search').addEventListener('click', () => resetPage());
    function clearFilters() {
      queryInput.value = ''; category = 'all'; scope = 'recent';
      [sourceSelect, languageSelect, periodSelect].forEach((control) => { control.value = 'all'; });
      sortSelect.value = 'newest';
      resetPage();
    }
    $('#reset-filters').addEventListener('click', clearFilters);
    $('#clear-active-filters').addEventListener('click', clearFilters);
    window.addEventListener('popstate', () => { readLocation(); visible = 12; applyFilters('none'); });
    readLocation();
    applyFilters('none');
  }

  const library = $('[data-library]');
  if (library) {
    let libraryCatalog = [];
    let visible = 24;
    const mode = library.dataset.library;
    function renderLibrary() {
      const candidates = mode === 'saved' ? saved.map((slug) => libraryCatalog.find((item) => item.slug === slug)).filter(Boolean) : libraryCatalog;
      const query = $('#library-query').value.trim();
      const items = query ? Search.filter(candidates, { query }) : candidates;
      const fragment = document.createDocumentFragment();
      for (const item of items.slice(0, visible)) {
        const row = createStoryRow(item);
        highlight($('h3 a', row), displayTitle(item), query);
        fragment.appendChild(row);
      }
      $('#library-list').replaceChildren(fragment);
      $('#library-count').textContent = `${items.length} 条${mode === 'saved' ? '收藏' : '收录'}`;
      $('#library-empty').hidden = items.length > 0;
      $('#library-more').hidden = items.length <= visible;
      syncSaved();
    }
    loadCatalog().then((data) => {
      libraryCatalog = data;
      renderLibrary();
      $('#library-query').addEventListener('input', () => { visible = 24; renderLibrary(); });
      $('#library-more').addEventListener('click', () => { visible += 24; renderLibrary(); });
      document.addEventListener('readinglistchange', renderLibrary);
    }).catch(() => {
      $('#library-count').textContent = '暂时无法读取完整列表';
      toast('资讯列表加载失败，请刷新重试');
    });
  }

  const progress = $('#reading-progress');
  const backTop = $('#back-top');
  let scheduled = false;
  function updateScroll() {
    if (backTop) backTop.hidden = window.scrollY < 600;
    if (progress) {
      const article = $('.article-body');
      const start = article.getBoundingClientRect().top + window.scrollY;
      const total = Math.max(article.offsetHeight - window.innerHeight + 140, 1);
      progress.style.width = `${Math.max(0, Math.min(1, (window.scrollY - start + 80) / total)) * 100}%`;
    }
    scheduled = false;
  }
  window.addEventListener('scroll', () => {
    if (!scheduled) { scheduled = true; requestAnimationFrame(updateScroll); }
  }, { passive: true });
  backTop?.addEventListener('click', () => window.scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' }));
  updateScroll();
})();
