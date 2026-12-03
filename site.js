(() => {
  'use strict';

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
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
  menuToggle?.addEventListener('click', () => {
    const open = navigation.classList.toggle('mobile-open');
    menuToggle.setAttribute('aria-expanded', String(open));
    menuToggle.setAttribute('aria-label', open ? '收起导航' : '打开导航');
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      const hadFocus = searchPanel?.contains(document.activeElement);
      closeSearch();
      if (hadFocus) searchToggle?.focus();
      navigation?.classList.remove('mobile-open');
      menuToggle?.setAttribute('aria-expanded', 'false');
      menuToggle?.setAttribute('aria-label', '打开导航');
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

  const list = $('#filterable-stories');
  if (list) {
    const rows = $$('.story-item', list);
    const queryInput = $('#news-query');
    const sourceSelect = $('#source-filter');
    const sortSelect = $('#sort-filter');
    const tabs = $$('.filter-tab');
    const more = $('#load-more');
    let category = 'all';
    let visible = 12;
    function readLocation() {
      const params = new URLSearchParams(location.search);
      queryInput.value = (params.get('q') || '').slice(0, 120);
      const desiredCategory = params.get('category') || 'all';
      category = tabs.some((tab) => tab.dataset.filter === desiredCategory) ? desiredCategory : 'all';
      const desiredSource = params.get('source') || 'all';
      sourceSelect.value = Array.from(sourceSelect.options).some((option) => option.value === desiredSource) ? desiredSource : 'all';
      sortSelect.value = params.get('sort') === 'oldest' ? 'oldest' : 'newest';
    }
    function applyFilters(updateURL = true) {
      const query = queryInput.value.trim().toLocaleLowerCase();
      const tokens = query.split(/\s+/u).filter(Boolean);
      const source = sourceSelect.value;
      const matching = rows.filter((row) => (category === 'all' || row.dataset.category === category)
        && (source === 'all' || row.dataset.source === source)
        && tokens.every((token) => row.dataset.search.includes(token)));
      matching.sort((a, b) => (Number(b.dataset.date) - Number(a.dataset.date)) * (sortSelect.value === 'oldest' ? -1 : 1));
      rows.forEach((row) => { row.hidden = true; });
      matching.forEach((row, index) => {
        row.hidden = index >= visible;
        list.appendChild(row);
      });
      tabs.forEach((tab) => {
        const active = tab.dataset.filter === category;
        tab.classList.toggle('active', active);
        if (active) tab.setAttribute('aria-current', 'true');
        else tab.removeAttribute('aria-current');
      });
      $('#result-count').textContent = `共 ${matching.length} 条资讯`;
      $('#news-empty').hidden = matching.length > 0;
      more.hidden = matching.length <= visible;
      if (updateURL) {
        const params = new URLSearchParams();
        if (queryInput.value.trim()) params.set('q', queryInput.value.trim());
        if (category !== 'all') params.set('category', category);
        if (source !== 'all') params.set('source', source);
        if (sortSelect.value === 'oldest') params.set('sort', 'oldest');
        history.replaceState(null, '', location.pathname + (params.size ? `?${params}` : ''));
      }
    }
    function resetPage() { visible = 12; applyFilters(); }
    tabs.forEach((tab) => tab.addEventListener('click', (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      category = tab.dataset.filter;
      resetPage();
    }));
    $('#news-search').addEventListener('submit', (event) => { event.preventDefault(); resetPage(); });
    queryInput.addEventListener('input', resetPage);
    sourceSelect.addEventListener('change', resetPage);
    sortSelect.addEventListener('change', resetPage);
    more.addEventListener('click', () => { visible += 12; applyFilters(false); });
    $('#reset-filters').addEventListener('click', () => {
      queryInput.value = '';
      sourceSelect.value = 'all';
      sortSelect.value = 'newest';
      category = 'all';
      resetPage();
    });
    window.addEventListener('popstate', () => { readLocation(); visible = 12; applyFilters(false); });
    readLocation();
    applyFilters(false);
  }

  const library = $('[data-library]');
  if (library) {
    let catalog = [];
    let visible = 24;
    const mode = library.dataset.library;
    const container = $('#library-list');
    const categories = { research: '大模型与研究', products: 'AI 产品', developers: '开发者工具', hardware: '智能硬件', industry: '产业与政策' };
    function element(tag, className, text) {
      const result = document.createElement(tag);
      if (className) result.className = className;
      if (text) result.textContent = text;
      return result;
    }
    function renderLibrary() {
      const query = $('#library-query').value.trim().toLocaleLowerCase();
      const items = (mode === 'saved' ? saved.map((slug) => catalog.find((item) => item.slug === slug)).filter(Boolean) : catalog)
        .filter((item) => [item.title, item.source, item.summary].join(' ').toLocaleLowerCase().includes(query));
      const fragment = document.createDocumentFragment();
      for (const item of items.slice(0, visible)) {
        if (!/^[a-zA-Z0-9_-]+$/.test(item.slug)) continue;
        const row = element('article', 'story-item story-row text-story');
        const content = element('div', 'story-content');
        const meta = element('div', 'story-meta');
        meta.append(element('span', 'category-label', categories[item.category] || '历史收录'), element('span', '', item.source));
        const value = item.published_at || item.first_seen;
        if (value && Number.isFinite(Date.parse(value))) {
          const time = element('time', '', new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(value)));
          time.dateTime = value;
          meta.appendChild(time);
        }
        const heading = element('h3');
        const link = element('a', '', item.title);
        link.href = `/articles/${item.slug}.html`;
        heading.appendChild(link);
        const bottom = element('div', 'story-bottom');
        const read = element('a', 'read-link', item.legacy ? '历史条目' : '查看摘要');
        read.href = link.href;
        const save = element('button', 'icon-button bookmark-button');
        save.type = 'button';
        save.dataset.save = item.slug;
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('class', 'icon');
        svg.setAttribute('aria-hidden', 'true');
        const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
        use.setAttribute('href', '/assets/icons.svg#bookmark');
        svg.appendChild(use);
        save.appendChild(svg);
        bottom.append(read, save);
        content.append(meta, heading);
        if (item.summary) content.appendChild(element('p', 'story-summary', item.summary));
        content.appendChild(bottom);
        row.appendChild(content);
        fragment.appendChild(row);
      }
      container.replaceChildren(fragment);
      $('#library-count').textContent = `${items.length} 条${mode === 'saved' ? '收藏' : '收录'}`;
      $('#library-empty').hidden = items.length > 0;
      $('#library-more').hidden = items.length <= visible;
      syncSaved();
    }
    fetch('/data/search.json', { cache: 'no-cache' }).then((response) => {
      if (!response.ok) throw new Error('catalog unavailable');
      return response.json();
    }).then((data) => {
      if (!Array.isArray(data)) throw new Error('invalid catalog');
      catalog = data;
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
