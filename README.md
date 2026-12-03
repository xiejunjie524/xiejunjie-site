# Frontier Tech Observer

An independent AI news index at `https://xiejunjie.indevs.in/`, deployed through
the existing Cloudflare Pages Git integration. The established domain and API
routing are managed separately and are not changed by this project.

## Build and preview

```bash
python -m pip install -r requirements.txt
python scripts/update_news_site.py --no-publish
python scripts/serve_preview.py --port 8876
```

To render without fetching feeds, use `--no-fetch --no-publish`. The optional
`--migrate-legacy` flag refreshes historical article layouts on first migration.
Existing article URLs are preserved. Never run a local preview without
`--no-publish` unless committing and pushing generated content is intended.

## Content and interface

- Twelve configured RSS/Atom sources, including official teams, research
  institutions, Chinese and international media, and labelled community news.
- Original titles, short attributed excerpts, explicit publication or collection
  times, canonical URL deduplication, and a six-item cap per source.
- Locally cached and resized WebP images; system fonts and a local Lucide sprite.
- Search, topic/source filters, sorting, pagination, local reading lists, dark
  mode, share/copy actions, and responsive news and article layouts.
- On-demand full-archive search, Chinese/English aliases, language/date filters,
  relevance ranking, topic shortcuts, and safely highlighted results.
- Clean public URLs with compatible historical `.html` addresses; immutable,
  content-addressed CSS/JS; CSP-authorized theme restoration before first paint.
- Shared templates for news, topics, sources, archives, about, contact, and 404.
- Stable RSS GUIDs and source dates, canonical/OG metadata, JSON-LD, and sitemap.
- Source checks are recorded in `data/catalog.json`. A failed source retains
  existing articles; fewer than two successful feeds abort the build before
  replacing published files.

Search and saved articles use `data/search.json`. Reading lists stay in the
reader's browser and do not require an account or send data to a server.

## Automated news publishing

The `Update tech news` GitHub Actions workflow runs every six hours and can also
be started manually. It tests the publisher, configures a Git bot identity,
fetches public news, and commits only generated pages, feeds, catalog data,
discovery files, and news images to `main`.
Git or direct-deployment failures fail the workflow instead of reporting success.

Cloudflare Pages is connected to this repository and publishes production at
`https://xiejunjie-site.pages.dev/`. This repository does not change the existing
tunnel or its API routing. Pages deployment status appears on the generated
commit as a `Cloudflare Pages` check.

Run the publishing tests with:

```bash
python -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/test-search.cjs
```

The local preview mirrors clean URL resolution, custom 404 content, and the
headers in `_headers`. Browser checks can run with an installed Playwright:

```bash
node tests/browser-smoke.cjs
node tests/browser-enhancements.cjs
```

`scripts/build_icons.cjs` regenerates the shipped icon sprite when an installed
`lucide` Node package is available. Runtime builds do not need Node or Lucide.
