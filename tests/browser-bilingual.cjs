const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');

const base = (process.env.SITE_URL || 'http://127.0.0.1:8876').replace(/\/$/, '');
const output = path.resolve(__dirname, '..', '.verification');

(async () => {
  const browser = await chromium.launch({ headless: true, ...(process.env.BROWSER_PATH ? { executablePath: process.env.BROWSER_PATH } : {}) });
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await context.newPage();
  const errors = [];
  const checks = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  const ready = () => page.waitForFunction(() => document.querySelector('#filterable-stories')?.getAttribute('aria-busy') === 'false');
  try {
    await fs.mkdir(output, { recursive: true });
    const response = await context.request.get(base + '/data/search.json');
    assert.equal(response.status(), 200);
    const catalog = await response.json();
    await page.goto(base + '/news', { waitUntil: 'networkidle' });
    await ready();
    await page.locator('#language-filter').selectOption('en');
    await ready();
    const slugs = await page.locator('#filterable-stories .story-item').evaluateAll(rows => rows.map(row => row.dataset.slug));
    const item = catalog.find(row => slugs.includes(row.slug) && row.title_zh && row.summary_zh);
    assert(item, 'A current English story with both translations');
    const row = page.locator(`.story-item[data-slug="${item.slug}"]`);
    assert.equal(await row.locator('h3 a').textContent(), item.title_zh);
    assert.equal(await row.locator('.story-summary').textContent(), item.summary_zh);
    assert.equal(await row.getAttribute('data-lang'), 'en');

    await page.locator('#news-query').fill(item.title);
    await ready();
    assert(await row.isVisible(), 'Original English title is searchable');
    assert.equal(await row.locator('h3 a').textContent(), item.title_zh);
    await page.locator('[data-search-scope="recent"]').click();
    await ready();
    assert(await row.isVisible(), 'Original English title is searchable without archive data');
    await page.locator('#news-query').fill(item.title_zh);
    await ready();
    assert(await row.isVisible(), 'Translated Chinese title is searchable');
    assert(await row.locator('h3 mark').count() > 0);
    checks.push('English and Chinese searches retain the Chinese headline in both search scopes; language filters use original language');

    await row.locator('[data-save]').click();
    await page.goto(base + '/saved', { waitUntil: 'networkidle' });
    const saved = page.locator(`#library-list .story-item[data-slug="${item.slug}"]`);
    await saved.waitFor();
    assert.equal(await saved.locator('h3 a').textContent(), item.title_zh);
    assert.equal(await saved.locator('.story-summary').textContent(), item.summary_zh);
    checks.push('Dynamically rendered reading list retains translated titles and summaries');

    await page.goto(base + '/articles/' + item.slug, { waitUntil: 'networkidle' });
    assert.equal(await page.locator('h1').textContent(), item.title_zh);
    assert((await page.locator('.article-original-title').textContent()).includes(item.title));
    assert.equal(await page.locator('.article-excerpt').textContent(), item.summary_zh);
    assert((await page.locator('.article-source-excerpt').textContent()).includes(item.summary));
    assert((await page.locator('.translation-label').textContent()).includes('机器翻译'));
    const canonical = await page.locator('link[rel="canonical"]').getAttribute('href');
    assert(canonical.endsWith('/articles/' + item.slug));
    const originalLink = page.locator('.article-original-action .original-link');
    assert(await originalLink.isVisible());
    const metadata = JSON.parse(await page.locator('script[type="application/ld+json"]').textContent());
    assert.equal(metadata.headline, item.title_zh);
    assert.equal(metadata.alternateName, item.title);
    assert.equal(metadata.inLanguage, 'zh-CN');
    checks.push('Article preserves English title/excerpt, machine translation attribution, original link and bilingual metadata');

    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `Article fits at ${width}px`);
    }
    await page.screenshot({ path: path.join(output, 'bilingual-article-desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(output, 'bilingual-article-mobile.png'), fullPage: true });
    await page.goto(base + '/news?lang=en', { waitUntil: 'networkidle' });
    await ready();
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `News fits at ${width}px`);
    }
    await page.screenshot({ path: path.join(output, 'bilingual-news-desktop.png') });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(output, 'bilingual-news-mobile.png') });
    checks.push('Chinese listings and bilingual articles fit mobile, tablet and desktop widths');

    const noJS = await browser.newContext({ javaScriptEnabled: false });
    const staticPage = await noJS.newPage();
    await staticPage.goto(base + '/news', { waitUntil: 'networkidle' });
    assert.equal(await staticPage.locator(`.story-item[data-slug="${item.slug}"] h3 a`).textContent(), item.title_zh);
    await noJS.close();
    checks.push('Chinese headlines render with JavaScript disabled');
    assert.deepEqual(errors, []);
    const report = { base, checks, sample: { slug: item.slug, title: item.title, title_zh: item.title_zh }, errors, checkedAt: new Date().toISOString() };
    await fs.writeFile(path.join(output, 'bilingual-report.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
