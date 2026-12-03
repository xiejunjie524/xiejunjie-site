# xiejunjie.indevs.in

Personal static website served through Cloudflare Tunnel.

## Local preview

```bash
python3 -m http.server 8787 --bind 127.0.0.1
```

## Routes

- `/` and static pages: local static site on `127.0.0.1:8787`
- `/health`: Hermes API Server on `127.0.0.1:8642`
- `/v1/*`: Hermes API Server on `127.0.0.1:8642`

## Automated news publishing

The `Update tech news` GitHub Actions workflow runs every six hours and can also
be started manually. It tests the publisher, configures a Git bot identity,
fetches public news, and commits only the generated HTML and RSS files to `main`.
Git or direct-deployment failures fail the workflow instead of reporting success.

Cloudflare Pages is connected to this repository and publishes production at
`https://xiejunjie-site.pages.dev/`. This repository does not change the existing
tunnel or its API routing. Pages deployment status appears on the generated
commit as a `Cloudflare Pages` check.

Run the publishing tests with:

```bash
python -m unittest discover -s tests -p 'test_*.py' -v
```
