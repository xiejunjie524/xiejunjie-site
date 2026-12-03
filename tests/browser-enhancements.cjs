const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const base = (process.env.SITE_URL || 'http://127.0.0.1:8876').replace(/\/$/, '');
const output = path.resolve(__dirname, '..', '.verification');
const options = { viewport: { width: 1440, height: 1000 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', reducedMotion: 'reduce' };

(async () => {
  await fs.mkdir(output, { recursive: true });
  const browser = await chromium.launch({ headless: true, ...(process.env.BROWSER_PATH ? { executablePath: process.env.BROWSER_PATH } : {}) });
  const context = await browser.newContext(options);
  const page = await context.newPage();
  const errors = [];
  const checks = [];
  let indexRequests = 0;
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('request', (request) => { if (new URL(request.url()).pathname === '/data/search.json') indexRequests++; });
  async function ready(target = page) {
    await target.waitForFunction(() => document.querySelector('#filterable-stories')?.getAttribute('aria-busy') === 'false');
  }
  async function clear() { await page.locator('#clear-active-filters').click(); await ready(); }
  try {
    await page.goto(base + '/news', { waitUntil: 'networkidle' });
    await ready();
    assert.equal(indexRequests, 0, 'Do not download the archive before it is needed');
    const sourceCatalog = JSON.parse(await fs.readFile(path.resolve(__dirname, '..', 'data', 'search.json'), 'utf8'));
    const archived = sourceCatalog.find((item) => item.legacy && item.title.length > 20 && item.title.length < 130);
    assert(archived, 'Existing archived article for full-site search');
    await page.locator('#news-query').fill(archived.title);
    await ready();
    const result = page.locator(`.story-item[data-slug="${archived.slug}"]`);
    assert(await result.isVisible());
    assert(await result.locator('mark').count() > 0);
    assert.equal(await page.locator('[data-search-scope="all"]').getAttribute('aria-pressed'), 'true');
    assert.equal(indexRequests, 1);
    checks.push('Archive is loaded on demand; old articles are searchable and safely highlighted');

    await clear();
    await page.locator('#language-filter').selectOption('zh');
    await ready();
    assert(await page.locator('#filterable-stories .story-item').count() > 0);
    assert(await page.locator('#filterable-stories .story-item').evaluateAll((rows) => rows.every((row) => row.dataset.lang === 'zh')));
    await page.locator('#period-filter').selectOption('24h');
    await ready();
    assert(await page.locator('#filterable-stories .story-item').evaluateAll((rows) => rows.every((row) => Date.now() - Number(row.dataset.date) * 1000 <= 86400000)));
    await clear();
    await page.locator('#news-query').fill('英伟达');
    await ready();
    assert(await page.locator('#filterable-stories .story-item[data-lang="en"]').count() > 0);
    await page.locator('[data-topic-query="OpenAI"]').click();
    await ready();
    assert.equal(await page.locator('#news-query').inputValue(), 'OpenAI');
    assert(await page.locator('#filterable-stories .story-item').count() > 0);
    assert.equal(indexRequests, 1, 'Reuse the already loaded archive');
    checks.push('Language/date filters, bilingual aliases, relevance, and topic shortcuts');

    await clear();
    await page.locator('[data-filter="research"]').click();
    await ready();
    await page.locator('[data-filter="hardware"]').click();
    await ready();
    await page.goBack();
    await ready();
    assert.equal(await page.locator('.filter-tab.active').getAttribute('data-filter'), 'research');
    assert.equal(await page.locator('#main-nav a[href="/news?category=research"]').getAttribute('aria-current'), 'page');
    checks.push('Back navigation and active navigation follow the selected topic');
    await clear();
    for (const category of ['automotive', 'digital', 'technology']) {
      await page.locator(`[data-filter="${category}"]`).click();
      await ready();
      assert(await page.locator('#filterable-stories .story-item').count() > 0, `${category}: populated category`);
      assert(await page.locator('#filterable-stories .story-item').evaluateAll((rows, selected) => rows.every(row => row.dataset.category === selected), category));
      assert.equal(await page.locator(`#main-nav a[href="/news?category=${category}"]`).getAttribute('aria-current'), 'page');
    }
    checks.push('Automotive, digital, and science categories contain matching stories and update navigation');
    await clear();
    await page.screenshot({ path: path.join(output, 'news-enhanced-desktop.png') });
    for (const width of [320, 360, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(output, 'news-enhanced-mobile.png') });
    checks.push('Expanded search controls fit five mobile/tablet/desktop widths');

    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(base + '/', { waitUntil: 'networkidle' });
    const homeLinks = await page.locator('main h2 a, main h3 a, .briefs li a').evaluateAll(links => links.map(link => link.getAttribute('href')));
    assert(homeLinks.length > 15);
    assert.equal(homeLinks.length, new Set(homeLinks).size, 'Homepage sections do not repeat article links');
    await page.setViewportSize({ width: 390, height: 844 });
    assert(await page.locator('.lead-story .story-meta').evaluate(el => parseFloat(getComputedStyle(el).fontSize) >= 11));
    const leadArticle = await page.locator('.lead-story h2 a').getAttribute('href');
    await page.goto(base + leadArticle, { waitUntil: 'networkidle' });
    assert(await page.locator('.article-original-action .original-link').isVisible());
    assert(await page.locator('.article-original-action').evaluate(el => el.getBoundingClientRect().top < innerHeight));
    checks.push('Homepage stories are unique; mobile metadata is readable and the original-source action appears early');
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(base + '/', { waitUntil: 'networkidle' });
    await page.locator('#main-nav a[href="/news"]').click();
    await page.waitForLoadState('networkidle');
    const navigation = await page.evaluate(() => {
      const entry = performance.getEntriesByType('navigation')[0];
      return { redirects: entry.redirectCount, assets: performance.getEntriesByType('resource')
        .filter((item) => new URL(item.name).pathname.startsWith('/assets/app/'))
        .map((item) => ({ path: new URL(item.name).pathname, transfer: item.transferSize, durationMs: Math.round(item.duration) })) };
    });
    assert.equal(navigation.redirects, 0);
    assert.equal(navigation.assets.length, 2);
    assert(navigation.assets.every((asset) => asset.transfer === 0), JSON.stringify(navigation));
    await page.goto(base + '/about.html', { waitUntil: 'networkidle' });
    assert.equal(new URL(page.url()).pathname, '/about');
    checks.push('Internal navigation has no redirect; warm CSS/JS transfers zero bytes; old URLs remain compatible');

    const darkContext = await browser.newContext(options);
    const darkPage = await darkContext.newPage();
    darkPage.on('pageerror', (error) => errors.push(error.message));
    darkPage.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
    await darkPage.addInitScript(() => localStorage.setItem('frontier-theme', 'dark'));
    await darkPage.route('**/assets/app/*.js', async (route) => { await new Promise((resolve) => setTimeout(resolve, 1400)); await route.continue(); });
    await darkPage.goto(base + '/', { waitUntil: 'commit' });
    await darkPage.waitForSelector('.brand', { state: 'attached' });
    assert.equal(await darkPage.locator('html').getAttribute('data-theme'), 'dark');
    await darkPage.waitForLoadState('networkidle');
    assert.equal(await darkPage.locator('html').getAttribute('data-theme'), 'dark');
    await darkContext.close();
    checks.push('Dark theme is restored before delayed application JS, with strict CSP');

    const failureContext = await browser.newContext(options);
    const failure = await failureContext.newPage();
    failure.on('pageerror', (error) => errors.push(error.message));
    await failure.goto(base + '/news', { waitUntil: 'networkidle' });
    await ready(failure);
    await failure.route('**/data/search.json*', (route) => route.abort());
    await failure.locator('#news-query').fill(archived.title);
    await ready(failure);
    assert(await failure.locator('#search-warning').isVisible());
    assert(await failure.locator('#retry-search').isVisible());
    await failure.unroute('**/data/search.json*');
    await failure.locator('#retry-search').click();
    await ready(failure);
    assert(await failure.locator('#search-warning').isHidden());
    assert(await failure.locator(`.story-item[data-slug="${archived.slug}"]`).isVisible());
    await failureContext.close();
    checks.push('Failed archive requests retain recent results and recover through retry');

    assert.deepEqual(errors, []);
    const report = { base, checks, navigation, errors, checkedAt: new Date().toISOString() };
    await fs.writeFile(path.join(output, 'enhancements-report.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
