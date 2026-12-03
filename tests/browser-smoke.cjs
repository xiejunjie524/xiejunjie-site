const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');

const base = (process.env.SITE_URL || 'http://127.0.0.1:8876').replace(/\/$/, '');
const output = path.resolve(__dirname, '..', '.verification');

(async () => {
  await fs.mkdir(output, { recursive: true });
  const browser = await chromium.launch({ headless: true, ...(process.env.BROWSER_PATH ? { executablePath: process.env.BROWSER_PATH } : {}) });
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', reducedMotion: 'reduce' });
  const page = await context.newPage();
  const errors = [];
  const checks = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (value) => { window.__lastCopied = value; } } });
    Object.defineProperty(navigator, 'share', { configurable: true, value: async (value) => { window.__lastShared = value; } });
    window.__layoutShifts = 0;
    try { new PerformanceObserver((entries) => { for (const entry of entries.getEntries()) if (!entry.hadRecentInput) window.__layoutShifts += entry.value; }).observe({ type: 'layout-shift', buffered: true }); } catch { /* Older browsers may omit this metric. */ }
  });

  async function visit(route) {
    const response = await page.goto(base + route, { waitUntil: 'networkidle', timeout: 45000 });
    assert.equal(response.status(), 200, route);
    assert.equal(await page.locator('h1').count(), 1, `${route}: one H1`);
    assert.equal(await page.locator('link[rel="canonical"]').count(), 1, `${route}: canonical`);
    assert(await page.locator('.brand').isVisible(), `${route}: brand visible`);
    assert(await page.locator('meta[name="description"]').getAttribute('content'), `${route}: description`);
  }
  async function noOverflow(label) {
    const size = await page.evaluate(() => ({ width: innerWidth, scrollWidth: document.documentElement.scrollWidth }));
    assert(size.scrollWidth <= size.width + 1, `${label}: ${JSON.stringify(size)}`);
  }

  try {
    await visit('/');
    assert(await page.locator('.lead-image img').evaluate((image) => image.complete && image.naturalWidth > 0));
    const metrics = await page.evaluate(() => {
      const nav = performance.getEntriesByType('navigation')[0];
      const resources = performance.getEntriesByType('resource');
      return { domContentLoadedMs: Math.round(nav.domContentLoadedEventEnd), loadMs: Math.round(nav.loadEventEnd), requests: resources.length + 1, transferredBytes: nav.transferSize + resources.reduce((sum, entry) => sum + entry.transferSize, 0), layoutShift: window.__layoutShifts };
    });
    for (const width of [320, 360, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await noOverflow(`home ${width}`);
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: path.join(output, 'desktop.png') });
    checks.push('Homepage imagery, metadata, and six responsive widths');

    await page.locator('#theme-toggle').click();
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
    await page.reload({ waitUntil: 'networkidle' });
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
    await page.screenshot({ path: path.join(output, 'dark.png') });
    await page.locator('#theme-toggle').click();
    checks.push('Theme toggle survives reload');
    await page.locator('[data-copy$="/rss.xml"]').click();
    assert.equal(await page.evaluate(() => window.__lastCopied), 'https://xiejunjie.indevs.in/rss.xml');
    checks.push('RSS copy action uses the published feed address');

    await visit('/news.html');
    const total = Number(await page.locator('#filterable-stories').getAttribute('data-total'));
    assert(total > 12, 'Expanded source coverage');
    assert.equal(await page.locator('#filterable-stories .story-item:visible').count(), 12);
    await page.locator('#load-more').click();
    assert.equal(await page.locator('#filterable-stories .story-item:visible').count(), 24);
    await page.locator('[data-filter="research"]').click();
    assert((await page.locator('#filterable-stories .story-item:visible').evaluateAll((rows) => rows.every((row) => row.dataset.category === 'research'))));
    await page.locator('[data-filter="all"]').click();
    await page.locator('#source-filter').selectOption('openai');
    assert(await page.locator('#filterable-stories .story-item:visible').count() > 0);
    assert((await page.locator('#filterable-stories .story-item:visible').evaluateAll((rows) => rows.every((row) => row.dataset.source === 'openai'))));
    await page.locator('#news-query').fill('zzzz-unique-no-result-999');
    await page.waitForFunction(() => document.querySelector('#filterable-stories').getAttribute('aria-busy') === 'false');
    assert(await page.locator('#news-empty').isVisible());
    await page.locator('#reset-filters').click();
    await page.locator('#sort-filter').selectOption('oldest');
    const dates = await page.locator('#filterable-stories .story-item:visible').evaluateAll((rows) => rows.map((row) => Number(row.dataset.date)));
    assert(dates.every((value, index) => index === 0 || dates[index - 1] <= value));
    await page.locator('#sort-filter').selectOption('newest');
    const savedSlug = await page.locator('#filterable-stories .story-item:visible [data-save]').first().getAttribute('data-save');
    await page.locator('#filterable-stories .story-item:visible [data-save]').first().click();
    assert.equal(await page.locator('#saved-count').textContent(), '1');
    await page.screenshot({ path: path.join(output, 'news-desktop.png') });
    checks.push('News search, topic/source filters, no-results reset, sorting, and load more');

    await visit('/saved.html');
    await page.waitForFunction(() => document.querySelector('#library-count').textContent === '1 条收藏');
    assert.equal(await page.locator('#library-list .story-item').count(), 1);
    await page.reload({ waitUntil: 'networkidle' });
    assert.equal(await page.locator('#library-list [data-save]').first().getAttribute('data-save'), savedSlug);
    await page.locator('#library-list [data-save]').first().click();
    assert(await page.locator('#library-empty').isVisible());
    checks.push('Reading list saves, persists, and removes stories');

    await visit('/archive.html');
    await page.waitForFunction(() => document.querySelector('#library-list .story-item'));
    const archiveTitle = await page.locator('#library-list h3').first().textContent();
    await page.locator('#library-query').fill(archiveTitle.slice(0, 18));
    assert(await page.locator('#library-list .story-item').count() > 0);
    checks.push('Archive search retrieves existing stories');

    await visit('/');
    await page.locator('#search-toggle').click();
    assert(await page.locator('#global-query').evaluate((input) => input === document.activeElement));
    await page.locator('#global-query').fill('OpenAI');
    await page.locator('#global-query').press('Enter');
    await page.waitForURL((url) => ['/news', '/news.html'].includes(url.pathname) && url.searchParams.get('q') === 'OpenAI');
    await page.waitForLoadState('networkidle');
    assert(await page.locator('#filterable-stories .story-item:visible').count() > 0);
    checks.push('Header search navigates to filtered results');

    const articleHref = await page.locator('#filterable-stories .story-item:visible h3 a').first().getAttribute('href');
    await visit(articleHref);
    assert(await page.locator('.original-link').isVisible());
    const external = new URL(await page.locator('.original-link').getAttribute('href'));
    assert(['http:', 'https:'].includes(external.protocol));
    assert(await page.locator('.article-context time').getAttribute('datetime'));
    await page.locator('#share-article').click();
    assert((await page.evaluate(() => window.__lastShared.url)).endsWith(articleHref));
    await page.locator('.article-actions [data-copy]').click();
    assert((await page.evaluate(() => window.__lastCopied)).endsWith(articleHref));
    await page.screenshot({ path: path.join(output, 'article-desktop.png') });
    checks.push('Article attribution, source link, and original time');
    await visit('/contact.html');
    await page.locator('[data-copy="2012666862"]').click();
    assert.equal(await page.evaluate(() => window.__lastCopied), '2012666862');
    checks.push('Contact copy action');

    for (const route of ['/news.html', '/projects.html', '/sources.html', '/about.html', '/contact.html', articleHref]) {
      await page.setViewportSize({ width: 390, height: 844 });
      await visit(route);
      await noOverflow(`mobile ${route}`);
      const buttons = await page.locator('button:visible').evaluateAll((elements) => elements.map((button) => ({ name: button.getAttribute('aria-label') || button.textContent.trim() || button.title })));
      assert(buttons.every((button) => button.name), `${route}: named buttons`);
    }
    await visit('/');
    await page.setViewportSize({ width: 320, height: 844 });
    const navigation = page.locator('#main-nav');
    const menuToggle = page.locator('#menu-toggle');
    assert.equal(await navigation.isVisible(), false, 'Mobile navigation is collapsed by default');
    await menuToggle.click();
    assert.equal(await menuToggle.getAttribute('aria-expanded'), 'true');
    assert.equal(await menuToggle.getAttribute('aria-label'), '关闭导航');
    assert.equal(await menuToggle.getAttribute('title'), '关闭导航');
    assert(await navigation.isVisible());
    assert.equal(await navigation.locator('a').evaluateAll((links) => links.every((link) => {
      const bounds = link.getBoundingClientRect();
      return bounds.left >= 0 && bounds.right <= innerWidth;
    })), true, 'Every expanded navigation link fits the narrow viewport');
    await page.keyboard.press('Escape');
    assert.equal(await navigation.isVisible(), false);
    assert.equal(await menuToggle.evaluate((button) => button === document.activeElement), true);
    assert.equal(await menuToggle.getAttribute('title'), '打开导航');
    await page.setViewportSize({ width: 390, height: 844 });
    await menuToggle.click();
    assert.equal(await navigation.isVisible(), true);
    await page.locator('#main-nav a[href="/news?category=hardware"]').click();
    await page.waitForLoadState('networkidle');
    assert.equal(await page.locator('.filter-tab.active').getAttribute('data-filter'), 'hardware');
    await page.screenshot({ path: path.join(output, 'news-mobile.png') });
    await visit('/');
    await page.screenshot({ path: path.join(output, 'mobile.png') });
    await page.locator('#theme-toggle').click();
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
    await page.locator('#theme-toggle').click();
    checks.push('Mobile navigation collapses, fits 320px, closes by Escape, and restores focus; theme and page controls work');

    const discovery = await page.evaluate(async () => {
      const feedResponse = await fetch('/rss.xml', { cache: 'no-cache' });
      const feedText = await feedResponse.text();
      const feed = new DOMParser().parseFromString(feedText, 'application/xml');
      const sitemapResponse = await fetch('/sitemap.xml', { cache: 'no-cache' });
      const sitemap = new DOMParser().parseFromString(await sitemapResponse.text(), 'application/xml');
      return { rssStatus: feedResponse.status, rssItems: feed.querySelectorAll('item').length,
        attributed: feedText.includes('<source '), sitemapStatus: sitemapResponse.status,
        sitemapLocations: sitemap.querySelectorAll('loc').length };
    });
    assert.equal(discovery.rssStatus, 200);
    assert(discovery.rssItems > 0 && discovery.attributed);
    assert.equal(discovery.sitemapStatus, 200);
    assert(discovery.sitemapLocations > 0);
    const missingPage = await context.newPage();
    missingPage.on('pageerror', (error) => errors.push(error.message));
    const missing = await missingPage.goto(base + '/definitely-missing-page-123', { waitUntil: 'networkidle' });
    assert.equal(missing.status(), 404);
    if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) {
      assert((await missingPage.locator('h1').textContent()).includes('这一页暂时不在这里'));
    }
    await missingPage.close();
    checks.push('RSS, sitemap, and genuine 404 status');
    assert.deepEqual(errors, [], 'No browser runtime or console errors');
    const report = { base, checks, totalNews: total, localBrowserMetrics: metrics, errors, checkedAt: new Date().toISOString() };
    await fs.writeFile(path.join(output, 'browser-report.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
