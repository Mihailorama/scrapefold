---
purpose: "Local dev workflow — clone, install, run, lint."
updated: "2026-06-29"
related:
  - testing.md
  - ../conventions/golden-rules.md
---

# Development workflow

## Prerequisites

- Python ≥ 3.11 (see `.python-version`)
- `uv` or `pip` for env management

## Clone + install

```bash
git clone https://github.com/mihailorama/scrapefold.git
cd scrapefold

# Editable install with test deps
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ./packages/enrichfold -e ".[test]"
```

Both editable distributions use this checkout. Scrapefold depends on Enrichfold.
The optional `ScrapefoldScrapeProvider` imports Scrapefold only when fetching a page.

## Build both distributions

```bash
python -m pip install build
python -m build
python -m build --wheel --outdir "$PWD/dist" packages/enrichfold
```

Build Enrichfold directly from the checkout. Hatch includes `../../src/enrichfold`
in the wheel, outside the packaging directory and therefore unavailable when
building from an Enrichfold source archive. Only Scrapefold ships an sdist.
Each wheel owns its own import package and console scripts (SCRAPEFOLD-67).

## Optional engine extras

For local benchmarking:

```bash
python -m pip install -e ./packages/enrichfold -e ".[all]"
```

## Run the CLI

```bash
scrapefold --help
scrapefold list-engines
scrapefold classify https://www.linkedin.com/in/someone

# Scrape a URL
scrapefold scrape https://example.com
scrapefold scrape https://example.com --json | jq '.engine'

# Crawl a site
scrapefold crawl https://docs.example.com --output site.md --max-pages 50
scrapefold crawl https://docs.example.com --per-page-dir ./pages/
```

## Run the MCP server

```bash
python -m pip install -e ./packages/enrichfold -e ".[mcp]"
scrapefold-mcp
```

## Lint / type-check / test

One-shot pre-commit gate:

```bash
./scripts/check.sh
```

Individual steps:

```bash
ruff check src tests
ruff format --check src tests
mypy src
pytest -m "not paid and not network"
```

## Project state snapshot

```bash
./scripts/describe.sh
```

Prints structure, last 5 commits, failing tests, TODOs.

## Adding a new engine

See [../../CONTRIBUTING.md](../../CONTRIBUTING.md) § "Add an engine". Five-step checklist: subclass `ScrapeEngine`, set NAME/CAPABILITIES/SUPPORTED_OPTIONS, implement `_fetch`, register in `engines/__init__.py`, add tests under `tests/test_engines/`.

## Env vars (used by engines, NOT loaded by scrapefold itself)

| Var | Engine |
|---|---|
| `FIRECRAWL_API_KEY` | firecrawl |
| `SCRAPINGBEE_API_KEY` | scrapingbee |
| `SCRAPINGDOG_API_KEY` | scrapingdog, scrapingdog_dedicated |
| `SCRAPERAPI_API_KEY` | scraperapi |
| `JINA_API_KEY` (alias `JINAAI_API_KEY`) | jina |
| `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | cloudflare |
| `OUTSCRAPER_API_KEY` | outscraper |
| `APIFY_API_TOKEN` | apify |
| `ANYSITE_API_KEY` | anysite |
| `SCRAPECREATORS_API_KEY` | scrapecreators |
| `SOCIALCRAWL_API_KEY` | socialcrawl |
| `EXA_API_KEY` | exa |
| `TGSTAT_API_TOKEN` | tgstat |
| `TELEMETR_API_TOKEN`, `TELEMETR_BASE_URL` | telemetr |
| `LABELUP_API_TOKEN`, `LABELUP_BASE_URL` | labelup |
| `TWINGLY_SEARCH_KEY` | twingly |
| `OXYLABS_USERNAME`, `OXYLABS_PASSWORD` | oxylabs |
| `PIXELRAG_BIN` | pixelrag |

scrapefold does not call `load_dotenv()`. Set them in your shell or use your own loader.

## RU routing (SCRAPEFOLD-19)

Set `SCRAPEFOLD_RU_PROXY` in the environment to use your own HTTP proxy for
Russian targets. The router respects a supplied proxy or rotation pool first.
An explicit non-Russian country disables the RU proxy default. Without a
proxy, local engines use their normal connection. An RU exit is not guaranteed.

The geofenced ladder tries HTTP, impersonate and Scrapling Stealth before
Oxylabs (`OXYLABS_USERNAME`, `OXYLABS_PASSWORD`) and Bright Data
(`BRIGHTDATA_API_KEY`, optional `BRIGHTDATA_UNLOCKER_ZONE`). These last
two use their own exits and the requested country. Remaining general engines
follow within the same walk budget. Set
`ScrapeOptions(extra={"max_cost_usd": 0})` to disallow paid attempts.

For other domains, pass `ScrapeOptions(country="ru")` to request the same
exit. A direct HTTP connect timeout with a requested country switches to
the geofenced ladder within the original time and cost budget.
