<!-- mcp-name: io.github.Mihailorama/scrapefold -->
<p align="center">
  <img src="docs/assets/logo.svg" alt="Scrapefold" width="420">
</p>

<p align="center">
  <strong>Turn any URL into clean markdown.</strong><br>
  One async Python interface over 56 URL engines — with automatic anti-bot escalation and LLM-ready output. Includes 33 search engines and cited answers.
</p>

<p align="center">
  <img src="docs/assets/demo.svg" alt="scrapefold scrape https://example.com → clean markdown, auto-escalating past Cloudflare" width="680">
</p>

<p align="center">
  <a href="https://pypi.org/project/scrapefold/"><img src="https://img.shields.io/pypi/v/scrapefold.svg" alt="PyPI version"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.11%2B-blue.svg" alt="Python 3.11+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="License: MIT"></a>
  <a href="https://github.com/mihailorama/scrapefold/actions/workflows/ci.yml"><img src="https://github.com/mihailorama/scrapefold/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="#"><img src="https://img.shields.io/badge/tests-1221%20passed-brightgreen.svg" alt="Tests"></a>
  <a href="https://pypi.org/project/scrapefold/"><img src="https://img.shields.io/pypi/dm/scrapefold.svg" alt="PyPI downloads"></a>
  <a href="https://github.com/mihailorama/scrapefold/stargazers"><img src="https://img.shields.io/github/stars/mihailorama/scrapefold?style=social" alt="GitHub stars"></a>
</p>

<p align="center">
  <strong>56 URL engines</strong> · <strong>5 anti-bot stacks handled</strong> (Cloudflare · Datadome · PerimeterX · Akamai · AWS WAF) · <strong>MIT</strong>
</p>

> ⭐ **If Scrapefold saves you a vendor rewrite, [star the repo](https://github.com/mihailorama/scrapefold) — it's the #1 way to help others find it.**

Scrapefold is the open-source scraping engine from [Datatera.ai](https://datatera.ai) — extracted from our commercial enterprise AI data platform and battle-tested in production against Cloudflare, Datadome, PerimeterX, and Akamai-protected sites.

## 30-second taste

```python
import asyncio
from scrapefold import scrape

async def main():
    result = await scrape("https://example.com")   # router picks the cheapest engine that works
    print(result.markdown)                          # always populated — LLM-ready
    print(result.engine, result.elapsed_ms)         # which engine ran, and how fast

asyncio.run(main())
```

```bash
pip install scrapefold
```

Need a stealth browser, a paid vendor, or a whole-site crawl? Same call — Scrapefold escalates only as far as it has to. [See the full quickstart →](#why-scrapefold)

### Download a file

```python
from scrapefold import fetch_file

file = await fetch_file("https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf")
print(file.filename, file.content_type, file.final_url, len(file.content))
```

`fetch_file` returns the file bytes in memory. It uses direct HTTP(S) and pins a checked public IP at each hop, with up to five redirects. HTTP errors raise `httpx.HTTPStatusError`. There is no engine fallback.

The default `timeout_s=30` covers DNS, redirects and the transfer. `max_bytes` defaults to 20 MiB. Exceeding it on the wire or after gzip decoding raises `scrapefold.FileTooLargeError`. The suggested filename comes from `Content-Disposition`, the final URL path or a type-based default. Missing or generic content types are checked against PDF, PNG, JPEG, ZIP and Office signatures.

## Engine Comparison

> Each row reflects the engine's typical behaviour against the four hardest target classes: static HTML, JS-rendered SPA, Cloudflare/Datadome-walled, and IP-geofenced. Run your own: `scrapefold list-engines` then `scrapefold scrape <url> --engines <name>`.

| Engine | scrapefold | Type | License | Static HTML | JS Render | Stealth | Speed | Cost |
|--------|:---:|------|---------|:--:|:--:|:--:|------|------|
| [**requests**](https://www.python-httpx.org/) | ✅ | Local | Apache | ★★★ | ☆☆☆ | ☆☆☆ | Ultra | Free |
| [**scrapling_fast**](https://github.com/D4Vinci/Scrapling) | ✅ | Local | BSD | ★★★ | ☆☆☆ | ★☆☆ | Ultra | Free |
| [**scrapling_stealth**](https://github.com/D4Vinci/Scrapling) | ✅ | Local | BSD | ★★★ | ★★★ | ★★★ | Medium | Free |
| [**crawl4ai**](https://github.com/unclecode/crawl4ai) | ✅ | Local | Apache | ★★★ | ★★★ | ★★☆ | Slow | Free |
| [**Lightpanda**](https://github.com/lightpanda-io/browser) | ✅ | Local | AGPL | ★★★ | ★★☆ | ☆☆☆ | Ultra | Free |
| [**Obscura**](https://github.com/h4ckf0r0day/obscura) | ✅ | Local | Apache | ★★★ | ★★☆ | ★★☆ | Fast | Free |
| [**pydoll**](https://github.com/autoscrape-labs/pydoll) | ✅ | Local | MIT | ★★★ | ★★★ | ★★★ | Medium | Free |
| [**Camoufox**](https://github.com/daijro/camoufox) | ✅ | Local | MIT | ★★★ | ★★★ | ★★★ | Slow | Free |
| [**Clearcote**](https://github.com/clearcotelabs/clearcote-browser) | ✅ | Local | BSD-3-Clause (open build) | ✓ | ✓ | ✓ | — | Free |
| [**ShardBrowser**](https://github.com/ProxyShard/ShardBrowser#licensing) | ✅ | Local | Restricted binary | ✓ | ✓ | ✓ | — | Free for scraping |
| [**Moli**](https://github.com/lexmount/moli) | ✅ | Local | MIT or Apache-2.0 | ✓ | ✓ | — | — | Free |
| [**Fortress**](https://github.com/tiliondev/fortress/blob/main/LICENSE) | ✅ | Local | Source-available | ✓ | ✓ | ✓ | — | Conditional |
| [**PixelRAG**](https://github.com/StarTrail-org/PixelRAG) | ✅ | Local | Apache | ★★☆ | ★★★ | ☆☆☆ | Medium | Free |
| [**cloakbrowser**](https://github.com/) | ✅ | Local | MIT | ★★☆ | ★★★ | ★★★ | Slow | Free |
| [**selenium**](https://github.com/SeleniumHQ/selenium) | ✅ | Local | Apache | ★★☆ | ★★★ | ★☆☆ | Slow | Free |
| [**Jina Reader**](https://jina.ai/reader/) | ✅ | SaaS | Free tier | ★★★ | ★★★ | ★★☆ | Fast | Free / $ |
| [**Keenable**](https://keenable.ai/) | ✅ | SaaS | Free tier | ★★★ | ★☆☆ | ★☆☆ | Fast | Free / $ |
| [**Firecrawl**](https://www.firecrawl.dev/) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Fast | $$ |
| [**Nimble**](https://www.nimbleway.com/) | ✅ | SaaS | Paid | — | — | — | — | Varies |
| [**TinyFish**](https://www.tinyfish.ai/) | ✅ | SaaS | Free fetch tier | — | — | — | — | Varies |
| [**Linkup**](https://www.linkup.so/) | ✅ | SaaS | Paid | — | — | — | — | Varies |
| [**ScrapingBee**](https://www.scrapingbee.com/) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Fast | $$ |
| [**Bright Data Web Unlocker**](https://brightdata.com/products/web-unlocker) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Slow | $$$ |
| [**Scrapingdog**](https://www.scrapingdog.com/) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Fast | $$ |
| [**Cloudflare BR**](https://developers.cloudflare.com/browser-rendering/) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Fast | $$ |
| [**Outscraper**](https://outscraper.com/) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Medium | $$ |
| [**Apify (LinkedIn)**](https://apify.com/) | ✅ | SaaS | Paid | ★★☆ | ★★★ | ★★★ | Medium | $$$ |
| [**Apify Actor**](https://apify.com/) | ✅ | SaaS | Paid | ★★☆ | ★★★ | ★★★ | Medium | $$$ |
| [**Anysite**](https://anysite.dev/) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Medium | $$ |
| [**Scrape Creators**](https://scrapecreators.com/) | ✅ | SaaS | Paid | — | — | ★★★ | Fast | $$ |
| [**LurkAPI**](https://lurkapi.com/) | ✅ | SaaS | Paid | — | — | ★★★ | Fast | $ |
| [**SociaVault**](https://sociavault.com/) | ✅ | SaaS | Paid | — | — | ★★★ | Fast | $$ |
| **TikTok public** | ✅ | Local | MIT | — | — | — | — | Free |
| **YouTube Data API** | ✅ | API | Free quota | — | — | — | — | Free |
| **Wikidata** | ✅ | API | CC0 data | — | — | — | — | Free |
| [**Social Fetch**](https://www.socialfetch.dev/) | ✅ | SaaS | Paid | — | — | ★★★ | Fast | $$ |
| [**SocialCrawl**](https://www.socialcrawl.dev/) | ✅ | SaaS | Paid | — | — | ★★★ | Fast | $$ |
| [**EnrichLayer**](https://enrichlayer.com/) | ✅ | SaaS | Paid | — | — | ★★★ | Fast | $$$ |
| [**SpyTrend**](https://spytrend.com/) | ✅ | SaaS | Free tier | — | — | ★★★ | Fast | $ |
| [**Telegram**](https://telegram.org/) | ✅ | Local | — | ★★☆ | ☆☆☆ | ☆☆☆ | Fast | Free |
| [**TGStat**](https://tgstat.com/) | ✅ | SaaS | Paid | — | — | ★★☆ | Fast | $$ |
| [**Telemetr**](https://telemetr.io/) | ✅ | SaaS | Paid | — | — | ★★☆ | Fast | $$ |
| [**LabelUp**](https://labelup.ru/) | ✅ | SaaS | Paid | — | — | ★★☆ | Fast | $$ |
| [**Oxylabs**](https://oxylabs.io/products/scraper-api/web) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Medium | $$ |
| [**ScraperAPI**](https://www.scraperapi.com/) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★★★ | Fast | $$ |
| [**Exa**](https://exa.ai/) | ✅ | SaaS | Paid | ★★★ | ★★☆ | ★★☆ | Fast | $$ |
| [**Serper**](https://serper.dev/) | ✅ | SaaS | Paid | ★★★ | ★★★ | ★☆☆ | Fast | $ |
| [**Twingly**](https://www.twingly.com/) | ✅ | SaaS | Paid | — | — | ★★☆ | Fast | $$$ |
| [**Maxun**](https://github.com/getmaxun/maxun) | ✅ | Local | AGPL | ★★★ | ★★★ | ★★☆ | Medium | Free (self-hosted) |
| [**Wayback**](https://web.archive.org/) | ✅ | Local | — | ★★☆ | ☆☆☆ | ☆☆☆ | Fast | Free |

**★★★** Excellent **★★☆** Good **★☆☆** Basic **☆☆☆** Not supported — **$** ~$0.1–0.5/1K req **$$** ~$1–3/1K req **$$$** ~$5–15/1K req

> [Full ladder, site-class routing, and budget enforcement →](docs/architecture/overview.md#anti-bot-escalation-ladder)

### Search, answers, maps and contacts

[Monid](docs/tools/reddit.md) supports explicit Reddit post and comment search with `MONID_API_KEY`.

[SproutsData](docs/enrichfold/README.md#sproutsdata) supports opt-in news, funding and job searches with `SPROUTS_API_KEY`.

[Social Fetch](docs/enrichfold/README.md#social-fetch) supports opt-in keyword search for X posts, LinkedIn posts and Instagram Reels with `SOCIALFETCH_API_KEY`.

One installation provides 56 URL engines, 33 search engines and five answer engines.
Use `pip install "scrapefold[browser]"` for the optional Playwright places browser.

```bash
scrapefold search "Python releases" --engines duckduckgo --json
scrapefold ask "Who created Python?" --engine perplexity --json
scrapefold places "cafe" --lat 52.52 --lng 13.405 --radius-m 500 --provider scrapingdog --max-requests 1 --json
```

```python
from scrapefold import search, ask, find_places, contacts_for

hits = await search("Python releases")
answer = await ask("Who created Python?")
places = await find_places("cafe", 52.52, 13.405, 500, provider="scrapingdog", max_requests=1)
contacts = await contacts_for(["https://example.com"])
```

The `enrichfold` command and existing `enrichfold.*` and `scrapefold.search.*` imports
remain available. The CLI and MCP servers read the real environment first, then
`~/.config/scrapefold/env`, then `~/.config/enrichfold/env`. Override the paths with
`SCRAPEFOLD_ENV_FILE` and `ENRICHFOLD_ENV_FILE`. Both files must be private
(`chmod 600`). See the [enrichment guide](docs/enrichfold/README.md).

Search adapters are enabled when their API key is present: `EXA_API_KEY`,
`PARALLEL_API_KEY`, `YOU_API_KEY`, `TAVILY_API_KEY`, `LINKUP_API_KEY`,
`SELTZ_API_KEY`, `TINYFISH_API_KEY`, `NIMBLE_API_KEY`, `OCTEN_API_KEY`, or
`BROWSERBASE_API_KEY`. Perplexity Search and Firecrawl Search run only when named,
for example `--engines perplexity,firecrawl`. Use
`SearchOptions(engines=("parallel", "tavily"))` to choose a fixed set.
URL fetch uses `ScrapeOptions(engines=("nimble",))`, `("tinyfish",)`, or
`("linkup",)` with the same vendor key. Browserbase Fetch works with
`ScrapeOptions(engines=("browserbase",))`.

### Treg catalog

Set `TREG_TOKEN` to use `SearchOptions(engines=("treg",))` for routed web
search, or `ScrapeOptions(engines=("treg",))` for routed
URL extraction. Page results retain `cost_usd`, `meta["treg_call_id"]`, and
`meta["treg_served_by"]`. Page calls have a server-enforced $0.01 ceiling;
override it with `extra={"treg_max_cost_usd": 0.05}`. Identity tokens also
need `TREG_ORG`; org-scoped tokens do not.

People search, company enrichment, email lookup, and other JSON catalog
sources use the bundled [TregClient and TregProvider](docs/enrichfold/README.md#treg-people-companies-and-other-catalog-sources).
The [Treg catalog](https://treg.to/catalog) documents each endpoint's native
inputs.

From the pictured services, Exa, Parallel, You.com, Tavily, Seltz, TinyFish,
Nimble, Linkup, and Browserbase support search. Scrapefold fetches
URLs with Exa, Oxylabs, Firecrawl, TinyFish, Nimble, Linkup, and Browserbase.
Kernel provides browser sessions and Browser Use runs browser tasks; these need
a separate browser workflow to be useful.

## How to Choose

| Your situation | Recommended engine(s) |
|---|---|
| Scheduled page changes and diffs | [Firecrawl monitors](docs/tools/agent-mode.md#firecrawl-page-monitors) with `FIRECRAWL_API_KEY`. List existing monitors with `scrapefold monitor list --json`. |
| Static blog or documentation site | **requests** — zero deps, sub-second |
| JS-rendered SPA, no anti-bot | **scrapling_fast** (free) or **Jina Reader** (free tier) |
| Cloudflare / Turnstile, free only | **scrapling_stealth** / **pydoll** / **Camoufox** (all free, local, raced) → **Firecrawl** / **ScrapingBee** (paid) |
| Cloudflare / Datadome / PerimeterX | **scrapling_stealth** (free) → **Firecrawl** / **ScrapingBee** (paid) |
| AWS WAF challenge or CAPTCHA with a 2Captcha key | **cloakbrowser** can submit the solved token and voucher; set `TWOCAPTCHA_API_KEY` or `ScrapeOptions(extra={"2captcha_api_key": key})`. Requires `scrapefold[cloakbrowser]`; a matching challenge creates a paid 2Captcha task. |
| Article body only, no nav/ads/boilerplate | any HTML engine + `ScrapeOptions(main_content=True)` — Trafilatura-backed, `pip install scrapefold[trafilatura]` |
| Russian sites (SCRAPEFOLD-19) | Set `SCRAPEFOLD_RU_PROXY` to an HTTP proxy URL for a Russian exit. General .ru, .рф and Yandex sites default to `country="ru"`. Specific routes such as VK and Yandex search take precedence. |
| Russian classifieds | [Extract item cards](docs/tools/classifieds.md) with `scrapefold classifieds URL --pages 2 --json` |
| High-volume crawl behind your own proxy fleet | `ScrapeOptions(proxies=(...))` — health-scored rotation ("proxy over proxy"): retries a blocked page behind a fresh exit IP before escalating a tier |
| Large crawl of a slow / rate-limiting origin | `ScrapeOptions(autothrottle=True)` — Scrapy-style adaptive per-host delay: eases toward observed latency, backs off hard on 429/503 |
| Structured JSON from any page, via **your** LLM | `extract(result, schema=..., llm=my_llm)` — ScrapeGraphAI-style schema extraction over a user-provided callable; no vendor LLM SDK |
| Web search by query (not a URL) | `await search("your query")` — multi-engine search (Serper, Exa, Parallel, You.com, Tavily, Linkup, Seltz, TinyFish, Nimble, Browserbase, or keyless DuckDuckGo when configured); explainable `score_breakdown` + `consensus` per result |
| Find advertisers and look up a Russian company by INN | [Enrichfold ad signals](docs/enrichfold/ad-signals.md) with Adyntel, Keys.so, EGRUL, Rusprofile and Kontur.Focus |
| Verify extracted values are grounded | `find_citations(result, result.json)` — pins each value back to a source-text span, flags anything absent from the page (`extract_into(..., cite=True)` stores coverage in `meta`) |
| Monitor a page for changes | `check_for_changes(url, store=SnapshotStore(dir))` — diffs against the last snapshot, returns a `ContentDiff` (similarity + added/removed lines) |
| Sync codebase (no `async`/`await`) | `scrape_sync(url)` / `crawl_site_sync(root)` — blocking wrappers that survive leaked event loops (e.g. Playwright Sync API in the same process) |
| Site that emits clean markdown via API | **Jina Reader** or **Keenable** — direct markdown, no parsing |
| Page is dead (404) or changed since you saw it | **wayback** — archive.org snapshot, honestly marked `source=archive.org` + timestamp |
| One fact from a long page (agents) | `scrapefold scrape <url> --focus "query"` or MCP `scrape_url(focus=...)` — BM25 keeps only relevant blocks |
| Visual layouts, tables, charts, or screenshots | **PixelRAG** — local `pixelshot` tiles + injected VLM/OCR reader → markdown / JSON |
| LLM-ready output, complex layouts | **Firecrawl** or **scrapling_stealth** |
| Public follower counts | [TikTok, YouTube and dated Wikidata observations](#public-follower-counts) |
| Social profiles, posts, channels, comments | **SocialCrawl** gateway + **Scrape Creators** structured JSON |
| Telegram analytics | **Telegram** free preview → **TGStat** / **Telemetr** structured APIs |
| Blog posts by keyword, brand mentions across the blogosphere | **Twingly** — Blog Search API; pass a query (`"datatera lang:en tspan:3m"`) or a blog URL for its recent posts |
| Cross-platform social stats | **LabelUp** normalized social profile/statistics output |
| LinkedIn / niche social | **Exa** (`people` / `company` public search) + **Apify (LinkedIn)** + **SocialCrawl** fallback |
| IP-geofenced targets | **Oxylabs** (`geo_location` via residential pool) — or **brightdata_unlocker** (tracked) |
| Self-hosted, all-in-one | **scrapling_stealth** + **crawl4ai** + **requests** ladder |
| Need MCP server for AI agents | `scrapefold-mcp` — built-in |

### Public follower counts

```python
from scrapefold import Policy, ScrapeOptions, scrape

free = ScrapeOptions(extra={"policy": Policy(paid_allowed=False)})
result = await scrape("https://www.tiktok.com/@nba", free)
profile = result.social
print(profile.followers, profile.followers_as_of, profile.followers_source)
```

`tiktok_public` checks the logged-out profile's handle. `youtube_data` needs
`YOUTUBE_API_KEY` and accepts channel URLs (`/channel/ID` or `/@handle`).
[Subscriber counts](https://developers.google.com/youtube/v3/docs/channels#statistics.subscriberCount)
are rounded down to three significant figures. Both readers report the UTC
retrieval time. Both include the public name, bio, `avatar_url`, profile URL and
`posts_count` when available. TikTok can also return `verified`, `following`
and `like_count`. The [YouTube channel resource](https://developers.google.com/youtube/v3/docs/channels)
does not expose those three fields, so they remain `None`.

For one [channels.list](https://developers.google.com/youtube/v3/docs/channels/list)
request, pass 2–50 distinct comma-separated channel IDs as the first argument
to `scrape` with `ScrapeOptions(engines=("youtube_data",))`. The result holds
a list of profiles in input order. Hidden or missing counts fail the request.

`wikidata` runs last on TikTok, YouTube, Instagram, Facebook and X, after all
allowed live readers have failed or been skipped.
It returns the latest unambiguous [P8687](https://www.wikidata.org/wiki/Property:P8687)
observation with a day-precision P585 date. **This can be years old.** Check
`followers_as_of` before using it. X and YouTube handles require an explicit
link to the numeric user ID or channel ID. Handles can change owners, so use
stable IDs when available. With `ScrapeOptions(engines=("wikidata",))` you can
also pass a property and account ID directly, e.g. `P6552:11348282` (X),
`P2397:CHANNEL_ID` (YouTube), `P2003:natgeo` (Instagram), `P2013:USERNAME`
(Facebook) or `P7085:nba` (TikTok). Matching is exact and case-sensitive.
The free ladder raises `AllEnginesFailed` when no reader can verify a count.

## Why Scrapefold?

Every scraping vendor has trade-offs. Scrapefold lets you switch between them with one line:

| Challenge | Without Scrapefold | With Scrapefold |
|-----------|--------------------|-----------------|
| Try a new vendor | Rewrite your pipeline | Change one string: `engines=("firecrawl",)` |
| Cascade on block pages | Hand-roll try/except chains | Built-in `is_suspicious` + ladder escalation |
| Whole-site crawl | Build sitemap parser + BFS + dedup | `await crawl_site(root, opts)` |
| Per-vendor caching | Re-implement per fetcher | Shared sha256 disk cache, mtime TTL |
| Engine connection reuse | Manual httpx pool per worker | `EnginePool` across crawl walks |
| LLM-ready output | Strip HTML by hand | `result.markdown` always populated |
| Migrate between vendors | Major refactor | Zero code changes — same `ScrapeResult` |

```python
import asyncio
from scrapefold import scrape, crawl_site, extract, ScrapeOptions

async def main():
    # Single URL, auto-engine — router picks the cheapest tier that works
    result = await scrape("https://example.com")
    print(result.markdown)        # always populated
    print(result.engine)          # which engine actually fetched it
    print(result.elapsed_ms)

    # Cloudflare-protected site — same call, router auto-escalates
    result = await scrape(
        "https://protected.example.com",
        opts=ScrapeOptions(render_js=True, stealth=True),
    )

    # Apify actors (token: APIFY_TOKEN)
scrapefold actor search "tiktok hashtag" --json
scrapefold actor info clockworks/tiktok-scraper --json      # input schema
scrapefold actor run apify/hello-world --input '{"message": "hi"}' --wait 120 --json
scrapefold actor items <datasetId|runId> --limit 50 --json

# Whole-site crawl with disk cache
    crawl = await crawl_site(
        "https://docs.example.com",
        # autothrottle: adaptive per-host delay — polite on slow / rate-limiting origins
        opts=ScrapeOptions(max_pages=50, max_depth=3, autothrottle=True),
        output="site.md",                       # stitched markdown
        per_page_dir="pages/",                  # one .md per URL
        cache_dir="~/.scrapefold/cache",
        cache_ttl_days=7,
    )
    print(f"{len(crawl.pages)} pages, {len(crawl.failures)} failures")

    # Structured extraction via YOUR LLM — scrapefold ships no vendor LLM SDK
    async def my_llm(prompt: str) -> str:
        ...  # call Claude / GPT / a local model — anything that returns text

    data = await extract(
        await scrape("https://shop.example.com/widget"),
        schema={"type": "object", "required": ["title", "price"]},  # or plain English
        llm=my_llm,
    )
    print(data)                   # {"title": ..., "price": ...}

asyncio.run(main())
```

## Supported Engines

| Engine | Type | License | Strengths | Install |
|--------|------|---------|-----------|---------|
| [**requests**](https://www.python-httpx.org/) | Local | Apache | Static HTML; ultra-fast | (built-in) |
| [**scrapling**](https://github.com/D4Vinci/Scrapling) | Local | BSD | Static + stealth modes | `pip install scrapefold[scrapling]` |
| [**crawl4ai**](https://github.com/unclecode/crawl4ai) | Local | Apache | JS rendering, markdown cleanup | `pip install scrapefold[crawl4ai]` |
| [**Lightpanda**](https://github.com/lightpanda-io/browser) | Local | AGPL-3.0 | Zig/V8 headless browser, ~1 s JS render, ~100 MB RAM; no stealth (announces itself as `Lightpanda/X.Y`) | release binary on PATH or `$LIGHTPANDA_BIN` (spawned as a separate process, not bundled) |
| [**Obscura**](https://github.com/h4ckf0r0day/obscura) | Local | Apache | Rust/V8 headless browser with a Chrome UA and fingerprint, driven over CDP (status, headers and cookies included); `extra["obscura_stealth"]` turns on TLS impersonation | release binary on PATH or `$OBSCURA_BIN`, plus `pip install scrapefold[obscura]` |
| [**pydoll**](https://github.com/autoscrape-labs/pydoll) | Local | MIT | Stealth Chromium over CDP — no WebDriver; clears Cloudflare / Turnstile | `pip install scrapefold[pydoll]` |
| [**Camoufox**](https://github.com/daijro/camoufox) | Local | MIT | Anti-detect Firefox; source-level fingerprint (fingerprint diversity vs. Chromium engines) | `pip install scrapefold[camoufox]` then `python -m camoufox fetch` |
| [**clearcote**](https://github.com/clearcotelabs/clearcote-browser) | Local | BSD-3-Clause (open build) | Chromium via the async Playwright SDK, with cloud and licence lookup disabled | `pip install "scrapefold[clearcote]"` |
| [**shardbrowser**](https://github.com/ProxyShard/ShardBrowser#licensing) | Local | MIT launcher, restricted engine | ShardX Chromium with a fresh temporary profile | `pip install "scrapefold[shardbrowser]"` then `shardx install` |
| [**moli**](https://github.com/lexmount/moli) | Local | MIT or Apache-2.0 | Standalone Rust browser with rendered HTML and HTTP status | [Release binary](https://github.com/lexmount/moli/releases) on PATH or set `MOLI_BIN` |
| [**fortress**](https://github.com/tiliondev/fortress) | Local | Source-available | Chromium via local CDP, subject to [production conditions](#optional-local-browsers) | Review the licence before installing `scrapefold[fortress]` |
| [**PixelRAG**](https://github.com/StarTrail-org/PixelRAG) | Local | Apache | Visual screenshot-tile capture via `pixelshot`, with injected VLM/OCR reader output in markdown / JSON | `pip install "scrapefold[pixelrag]"` on Python 3.12+, or set `PIXELRAG_BIN` |
| [**cloakbrowser**](https://github.com/) | Local | MIT | Anti-fingerprint browser | `pip install scrapefold[cloakbrowser]` |
| [**selenium**](https://github.com/SeleniumHQ/selenium) | Local | Apache | Classic JS rendering (deprecated) | `pip install scrapefold[selenium]` |
| [**Jina Reader**](https://jina.ai/reader/) | SaaS | Free tier | Direct markdown, no parsing | `pip install scrapefold[jina]` |
| [**Keenable**](https://keenable.ai/) | SaaS | Free tier | Web search + indexed/live URL-to-markdown fetch | (built-in — pure httpx) |
| [**Treg**](https://treg.to/) | SaaS | Per call | Routed web search and URL extraction; People search and other sources via `enrichfold.TregClient` | `TREG_TOKEN` |
| [**Firecrawl**](https://www.firecrawl.dev/) | SaaS | Paid | LLM-ready markdown + stealth | `pip install scrapefold[firecrawl]` |
| [**Nimble**](https://www.nimbleway.com/) | SaaS | Paid | v2 search and rendered page extraction | `NIMBLE_API_KEY` |
| [**TinyFish**](https://www.tinyfish.ai/) | SaaS | Free fetch tier | Search and URL fetch | `TINYFISH_API_KEY` |
| [**Linkup**](https://www.linkup.so/) | SaaS | Paid | Search and URL fetch | `LINKUP_API_KEY` |
| [**ScrapingBee**](https://www.scrapingbee.com/) | SaaS | Paid | Premium proxy + JS rendering | `pip install scrapefold[scrapingbee]` |
| [**Bright Data Web Unlocker**](https://brightdata.com/products/web-unlocker) | SaaS | Paid | Last-resort unblocking (residential network); `brightdata` alias | `BRIGHTDATA_API_KEY` + `BRIGHTDATA_UNLOCKER_ZONE` |
| [**Scrapingdog**](https://www.scrapingdog.com/) | SaaS | Paid | Cheaper proxy alternative | `pip install scrapefold[scrapingdog]` |
| [**Scrapingdog dedicated**](https://www.scrapingdog.com/) | SaaS | Paid | LinkedIn profile/company/job, Amazon product and Twitter JSON endpoints; first step of those ladders | `SCRAPINGDOG_API_KEY` |
| [**Cloudflare BR**](https://developers.cloudflare.com/browser-rendering/) | SaaS | Paid | Cloudflare-native browser API | `pip install scrapefold[cloudflare]` |
| [**Outscraper**](https://outscraper.com/) | SaaS | Paid | Niche aggregator scrapes | `pip install scrapefold[outscraper]` |
| [**Apify (LinkedIn)**](https://apify.com/) | SaaS | Paid | LinkedIn actor runs | `pip install scrapefold[apify]` |
| [**Apify Actor**](https://apify.com/) | SaaS | Paid | Universal public-social actor adapter | `pip install scrapefold[apify]` |
| [**Anysite**](https://anysite.dev/) | SaaS | Paid | General-purpose vendor | `pip install scrapefold[anysite]` |
| [**Scrape Creators**](https://scrapecreators.com/) | SaaS | Paid | Social-media JSON API (TikTok, IG, YouTube, X, Reddit) | (built-in — pure httpx) |
| [**LurkAPI**](https://lurkapi.com/) | SaaS | Paid | Scrape Creators-compatible social JSON API, about half the price | (built-in — pure httpx) |
| [**SociaVault**](https://sociavault.com/) | SaaS | Paid | Social-media JSON API, Scrape Creators-like resources | (built-in — pure httpx) |
| **TikTok public** | Local | Free | Logged-out profile followers | Built in |
| **YouTube Data API** | API | Free quota | Public subscriber counts | Built in, needs `YOUTUBE_API_KEY` |
| **Wikidata** | API | Free | Dated follower counts by account | Built in |
| [**Social Fetch**](https://www.socialfetch.dev/) | SaaS | Paid | Normalized social-media JSON API | (built-in — pure httpx) |
| [**SocialCrawl**](https://www.socialcrawl.dev/) | SaaS | Paid | Social-data JSON gateway (TikTok, IG, YouTube, Facebook, X, LinkedIn, Reddit, plus endpoint overrides) | (built-in — pure httpx) |
| [**EnrichLayer**](https://enrichlayer.com/) | SaaS | Paid | LinkedIn person/company/school/job enrichment JSON, Proxycurl-compatible (person also via X/Facebook URL, plus endpoint overrides) | (built-in — pure httpx) |
| [**SpyTrend**](https://spytrend.com/) | SaaS | Free tier | Facebook/TikTok ad-intelligence via MCP — ads, advertisers, webmaster networks, creatives | (built-in — pure httpx) |
| **Telegram** | Local | — | Public Telegram channel/message preview parser | (built-in) |
| **TGStat** | SaaS | Paid | Telegram channel/posts/post REST data | (built-in — pure httpx) |
| **Telemetr** | SaaS | Paid | Telegram channel/message analytics REST data | (built-in — pure httpx) |
| **LabelUp** | SaaS | Paid | Multi-platform social account statistics | (built-in — pure httpx) |
| [**Oxylabs**](https://oxylabs.io/products/scraper-api/web) | SaaS | Paid | Web Scraper API (realtime, residential geo) | (built-in — pure httpx) |
| [**ScraperAPI**](https://www.scraperapi.com/) | SaaS | Paid | Proxy + JS render, native markdown, AI Parser (`json`) | `pip install scrapefold[scraperapi]` |
| [**Exa**](https://exa.ai/) | SaaS | Paid | Search, Contents, Answer, Agent; LinkedIn people/company defaults | (built-in — pure httpx) |
| [**Serper**](https://serper.dev/) | SaaS | Paid | Fast, cheap page scrape — native markdown + JSON-LD | (built-in — pure httpx) |
| [**Twingly**](https://www.twingly.com/) | SaaS | Paid | Blog Search API — query-language search over the global blogosphere, posts as JSON + markdown digest | (built-in — pure httpx) |
| [**Maxun**](https://github.com/getmaxun/maxun) | Local | AGPL | Self-hosted no-code robot runs → structured JSON | (built-in — pure httpx) |

> **Adding your own engine?** Implement the `ScrapeEngine` interface — see [Adding a Custom Engine](#adding-a-custom-engine) below and [CONTRIBUTING.md](CONTRIBUTING.md) for the 5-step checklist.

### Optional local browsers

Select a browser for one call with `ScrapeOptions(engines=("moli",))` or
`scrapefold scrape https://example.com --engines moli`. For automatic routing on
one host, set `SCRAPEFOLD_EXTRA_ENGINES=clearcote,moli` in the environment or
in `~/.config/scrapefold/env` (mode 600). The environment wins, including an
empty value. The default is empty. The router adds free local browsers in
the listed order, skips duplicates and warns about unknown, paid or non-browser
names. Explicit engine lists keep their order and membership.

`pydoll` and `scrapling_stealth` run headless. To give them a real window, set
`SCRAPEFOLD_HEADED=1` and start Scrapefold with a display, on a server through
`xvfb-run -a scrapefold fetch https://example.com --engines pydoll`. Without a
display they log a warning and stay headless.

**Before setting `SCRAPEFOLD_EXTRA_ENGINES=fortress`**, read the
[Fortress Source Available License 1.1, §§1–4](https://github.com/tiliondev/fortress/blob/main/LICENSE).
Using the software constitutes acceptance. Development and evaluation are free.
For production, the “Paid-License Trigger” applies at **US$500,000 or more in
cumulative funding OR more than US$300,000 in annual recurring revenue** across
the organization. A subscription is then required unless a licence exception
or separate agreement applies. Personal non-commercial use is free. The current
engine requires sign-in for a key. Without a key the vendor supplies only its
first-generation engine. Fortress is excluded from automatic defaults and
the `all` extra.

See the [Linux screening results and release checks](docs/optional-browsers.md)
for the evidence behind each decision. Run `scrapefold doctor` for install hints.

## Installation

```bash
# Core only — requests engine, no third-party deps
pip install scrapefold

# One specific vendor
pip install "scrapefold[firecrawl]"
pip install "scrapefold[scrapling,jina]"
pip install "scrapefold[pixelrag]"  # PixelRAG upstream requires Python 3.12+

# Combined extras (Fortress requires a separate install)
pip install "scrapefold[all]"

# MCP server for AI agents (Claude Code, Cursor, etc.)
pip install "scrapefold[mcp]"

# Global CLI for agents: puts `scrapefold` on PATH
uv tool install "scrapefold[firecrawl,apify,mcp]"
```

API keys come from environment variables or a private env file,
`~/.config/scrapefold/env` (override with `SCRAPEFOLD_ENV_FILE`), one `KEY=value`
per line. Variables already set in the environment win. The file must be `chmod 600`:
a file readable by group or others is ignored with a warning.

Requires **Python 3.11+**.

PixelRAG's upstream package currently requires Python 3.12+. On Python 3.11,
run `pixelshot` from a separate environment and point `PIXELRAG_BIN` at that executable.

## CLI

```bash
# Single URL → markdown, falling back across providers (`fetch` is the agent name for `scrape`)
scrapefold fetch https://example.com
scrapefold fetch https://example.com --provider jina,firecrawl --json

# Pick a specific engine
scrapefold scrape https://example.com --engines firecrawl --json

# Whole-site crawl
scrapefold crawl https://docs.example.com --max-pages 50 --output site.md

# One .md per URL (for downstream parsers)
scrapefold crawl https://docs.example.com --per-page-dir pages/

# List engines and their availability
scrapefold list-engines

# Classify a URL's site class (cloudflare_protected / datadome_protected / etc.)
scrapefold classify https://example.com

# One-click MCP registration into your AI client (see below)
scrapefold install claude

# Health check: version, MCP extra, per-engine availability
scrapefold doctor

# Self-update (or just check): pip upgrade via the running interpreter
scrapefold update --check
scrapefold update --extras mcp
```

## MCP Server (for Claude Code, Cursor, agents)

One-click install:

```bash
pip install "scrapefold[mcp]"
scrapefold install claude    # Claude Code
scrapefold install codex     # Codex CLI
scrapefold install cursor    # Cursor
scrapefold install vscode    # VS Code
scrapefold install generic   # print JSON config for any other client
```

Or drop into any client's MCP config manually:

```json
{ "mcpServers": { "scrapefold": { "command": "scrapefold-mcp", "args": [] } } }
```

Exposes `scrape_url`, `crawl_site`, `list_engines`, `classify_url`, `search` and `ask` over stdio. Failures come back structured (`{"error", "failures"}`), never as error-page HTML posing as content.

**Setting up with an AI agent?** Just tell it:

```
fetch https://scrapefold.com/install.md
```

— a complete, agent-readable setup instruction (install → verify CLI → register MCP). It's idempotent: safe to run on a machine where scrapefold is already set up.

## Calling from Node.js or TypeScript

Scrapefold is a Python package. There is no HTTP service and no TypeScript
fetch client (`@mihailorama/enrichfold` on npm is offline identity checks only).
The supported way from Node is the CLI:

```ts
import { execFile } from "node:child_process";
import { promisify } from "node:util";

const run = promisify(execFile);
const { stdout } = await run("scrapefold", ["fetch", url, "--json"], { timeout: 120_000 });
const page = JSON.parse(stdout); // url, markdown, text, html, engine, cost_usd, failures
```

Exit code 1 means every provider failed, with the reason on stderr. Search uses
`scrapefold search "query" --json` the same way.

- **Scripts on a workstation or devserver:** install once with
  `uv tool install "scrapefold[firecrawl,apify,mcp]"`, keys in
  `~/.config/scrapefold/env` (SCRAPEFOLD-64).
- **Deployed web app:** run the fetch in a Python worker or job that already
  ships with the app (Temporal activity, queue worker, cron container) and hand
  the result to the TypeScript side. If the app has only a Node container, add
  Python and `pip install "scrapefold[firecrawl,apify]"` to that image and call
  the CLI as above. Pass keys as environment variables there.

## How is this different from Firecrawl / Crawl4AI / Scrapling / Jina?

They're not competitors — **they're engines inside scrapefold.** Firecrawl, Crawl4AI, Scrapling, Jina Reader, ScrapingBee, and 20+ others are all wrapped behind one `ScrapeOptions`/`ScrapeResult` interface. scrapefold's job is the layer above any single vendor:

- **Routing** — classify the URL (Cloudflare-protected? LinkedIn? plain blog?) and walk a per-class ladder from free local engines to paid APIs, stopping at the first good response.
- **Honesty** — block pages and CAPTCHA shells are detected as suspicious and trigger escalation instead of being returned as "content".
- **One interface** — switching vendors is a one-string change, not a pipeline rewrite. The MCP server stays deliberately small: 4 tight tools, no bloat in your agent's context.

If you love one vendor, pin it: `--engines firecrawl`. If you don't want to choose, don't: `scrape(url)` picks the cheapest tier that works.

## Unified Result Format

Every engine returns the same `ScrapeResult` dataclass:

```python
@dataclass(frozen=True, slots=True)
class ScrapeResult:
    url: str                   # final URL after redirects
    text: str                  # plain text — always populated
    markdown: str              # markdown — always populated
    html: str | None           # raw HTML when the engine returned it
    json: dict | None          # structured data when native
    engine: str                # which engine produced this
    elapsed_ms: int            # wall-clock time
    meta: dict                 # engine-specific metadata (status_code, headers, ...)
    links: list[str]           # absolute HTTP(S) page links, deduplicated in source order
```

`ScrapeOptions(include_external_links=True)` includes off-host links in `res.links`.
The default keeps same-host links only. `include_links=False` leaves the list empty.
Links come from HTML anchors, resolving against the final URL and any HTML `<base>`.
Markdown-only results support inline Markdown links. Fragments, non-HTTP schemes,
image links and malformed URLs are omitted. These options do not change page content
or let `crawl_site()` follow external sites. Old cache entries without this field read
as an empty list until expiry. Set `skip_cache=True` to bypass them.

`from scrapefold import discover_urls` exposes the existing sitemap/robots/BFS discovery
function. It still discovers same-host, crawlable URLs only, capped by `max_urls`.

Firecrawl's `screenshot_b64` is plain base64, ready for an image consumer. The adapter
normalizes screenshot URLs, image data URIs and base64 inside the library, preserving
the image bytes. An unavailable or malformed optional screenshot leaves the field `None`
and keeps page content. Firecrawl `raw_html` fills `result.html` when native `html` is absent.
HTTP request logs omit query strings so signed screenshot URLs do not expose credentials.

`await crawl_site(root, concurrency=4)` fetches up to four pages at once by
default, including during breadth-first link discovery. Pass `concurrency=1`
for serial pages. Polite mode and AutoThrottle always fetch one page at a time.
The same keyword works with `crawl_site_sync`.

Pages, failures and stitched content stay in discovery order. Each URL keeps its
own `timeout_s` and `extra["max_cost_usd"]` limits across engine attempts, so
parallel pages cost no more than serial ones. Free engines in a single ladder
step can race for the first usable response.

`crawl_site()` returns the following fields.

```python
@dataclass(frozen=True, slots=True)
class CrawlResult:
    pages: tuple[ScrapeResult, ...]
    stitched_path: Path              # all pages concatenated to one .md
    failures: tuple[str, ...]        # "<url>:<ExceptionType>:<detail>"
```

Each page's nav, header and footer are dropped: blocks repeated on at least half
of the crawled pages are removed (`ScrapeOptions(strip_boilerplate=False)` keeps
full pages).

## Anti-bot Detection

Scrapefold ships a content-quality detection module (`scrapefold.detection`) that decides when the router should escalate to a more expensive engine:

```python
from scrapefold.detection import is_suspicious, reclassify_from_response

# is_suspicious returns True on:
# - empty / whitespace-only response
# - short text + HTTP 4xx/5xx
# - antibot phrases ("Just a moment...", "Verify you are human", ...)
# - >50% <noscript> domination
# - >90% <script> domination
# - HTTP 403 / 429 / 503 regardless of body length

# reclassify_from_response detects vendor anti-bot stacks from cookies/headers:
# Cloudflare, Datadome, PerimeterX, Akamai
site_class = reclassify_from_response(
    body=response.text,
    cookies=response.cookies,
    headers=response.headers,
    status_code=response.status_code,
)
# → "cloudflare_protected" | "datadome_protected" | None
```

## Architecture

<p align="center">
  <img src="docs/assets/architecture.svg" alt="Scrapefold architecture: the router classifies a URL and walks a per-site-class ladder, escalating from free local engines (T0–T2) to paid vendor APIs (T3) and stopping at the first non-suspicious response." width="780">
</p>

<details>
<summary>ASCII fallback (for terminal viewers)</summary>

```
                        ┌──────────────────────────────┐
                        │      Your Application        │
                        └──────────┬───────────────────┘
                                   │
                        ┌──────────▼───────────────────┐
                        │       ScrapeRouter           │
                        │   scrape() / crawl_site()    │
                        └──────────┬───────────────────┘
                                   │
       ┌──────────┬───────┬────────┴────────┬──────────┬──────────┐
       ▼          ▼       ▼                 ▼          ▼          ▼
  ┌──────────┐ ┌──────────┐ ┌────────────┐ ┌──────────┐ ┌──────────┐
  │ requests │ │ scrapling│ │  crawl4ai  │ │ cloak    │ │ selenium │
  │  (local) │ │ stealth  │ │  (local)   │ │ browser  │ │ (local)  │
  └──────────┘ └──────────┘ └────────────┘ └──────────┘ └──────────┘
       │             │             │             │            │
  ┌──────────┐ ┌──────────┐ ┌────────────┐ ┌──────────┐ ┌──────────┐
  │ Jina     │ │ Firecrawl│ │ Scraping   │ │ Scraping │ │ Cloudfl. │
  │ Reader   │ │ (SaaS)   │ │ Bee (SaaS) │ │ dog SaaS │ │ BR SaaS  │
  └──────────┘ └──────────┘ └────────────┘ └──────────┘ └──────────┘
       │             │             │             │            │
       └─────────────┴──────┬──────┴─────────────┴────────────┘
                            │
                  ┌─────────▼────────┐
                  │   ScrapeResult   │
                  │  (text/markdown/ │
                  │   html/json)     │
                  └──────────────────┘
```

</details>

## Engine Selection Logic

When no engine is explicitly specified, the router selects one automatically:

1. **Explicit pin** — `ScrapeOptions(engines=("firecrawl",))` overrides everything.
2. **Site class** — classifier inspects URL + cookies/headers; e.g., a Cloudflare-protected site routes to the `cloudflare_protected` ladder.
3. **Capability filter** — `ScrapeOptions(render_js=True, stealth=True)` drops engines whose `EngineCapabilities` don't support those features.
4. **Cost-ordered cascade** — within the eligible set, try cheapest first; escalate on `is_suspicious` or `AllEnginesFailed`.

```python
# Pin to specific engines (order matters)
opts = ScrapeOptions(engines=("requests", "scrapling_stealth", "firecrawl"))

# Restrict by capability — router picks the cheapest available
opts = ScrapeOptions(render_js=True, stealth=True)

# CLI equivalent
# scrapefold scrape <url> --engines requests,scrapling_stealth,firecrawl
```

## Adding a Custom Engine

This example reads saved HTML offline. Register a loader that returns the engine
class, then select the engine by name.

```python
from scrapefold import EngineCapabilities, ScrapeEngine, ScrapeOptions, ScrapeResult, scrape_sync
from scrapefold.engines import register
from scrapefold.html_to_text import html_to_both

pages = {"https://example.com/": "<h1>Saved page</h1><p>Hello from the archive.</p>"}


class MyEngine(ScrapeEngine):
    NAME = "my_engine"
    CAPABILITIES = EngineCapabilities(requires_api_key=False)

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        html = pages[url]
        text, markdown = html_to_both(html, base_url=url)
        return ScrapeResult(
            url=url, text=text, markdown=markdown, html=html, engine=self.NAME, elapsed_ms=0
        )


register(MyEngine.NAME, lambda: MyEngine)
result = scrape_sync("https://example.com/", ScrapeOptions(engines=("my_engine",)))
print(result.markdown)
```

Full 5-step checklist: [CONTRIBUTING.md](CONTRIBUTING.md).

## Related Projects

Scrapefold integrates with these excellent projects:

| Project | Description |
|---------|-------------|
| [Scrapling](https://github.com/D4Vinci/Scrapling) | Modern anti-fingerprint Python scraping with stealth-browser mode |
| [Crawl4AI](https://github.com/unclecode/crawl4ai) | LLM-friendly web crawler with markdown cleanup |
| [Firecrawl](https://www.firecrawl.dev/) | Vendor-managed scraping API with native markdown output |
| [Jina Reader](https://jina.ai/reader/) | `r.jina.ai/<url>` — instant URL-to-markdown |
| [ScrapingBee](https://www.scrapingbee.com/) | Headless-browser scraping API with premium proxies |
| [Scrapingdog](https://www.scrapingdog.com/) | Affordable proxy + browser API |
| [Cloudflare Browser Rendering](https://developers.cloudflare.com/browser-rendering/) | Headless Chrome at the Cloudflare edge |
| [BeautifulSoup](https://www.crummy.com/software/BeautifulSoup/) | HTML parser used internally by the BFS discovery |
| [httpx](https://www.python-httpx.org/) | Async HTTP client powering the `requests` engine |
| [Docfold](https://github.com/mihailorama/docfold) | Sibling project — turn any document into structured data |

### Built by

Scrapefold is built and maintained by **[Mike Sadofyev](https://www.linkedin.com/in/michael-sadofyev/)** (CEO, [Datatera.ai](https://datatera.ai)), alongside a small ecosystem of AI-data tooling:

| Project | Description |
|---------|-------------|
| [Datatera.ai](https://datatera.ai) | AI-powered data transformation and document processing platform |
| [Docfold](https://github.com/mihailorama/docfold) | Sibling open-source project — turn any document into structured data |
| [Orquesta AI](https://orquestaai.com) | AI orchestration and agent management platform |
| [AI Agent Labs](https://aiagentlbs.com) | AI agent services and location-based intelligence |

**Connect:** [LinkedIn](https://www.linkedin.com/in/michael-sadofyev/) · [X / Twitter](https://x.com/MikeSadofyev) · [GitHub](https://github.com/Mihailorama)

> ⭐ **Found Scrapefold useful?** [Star it on GitHub](https://github.com/mihailorama/scrapefold) and share it — it genuinely helps the project reach more developers.

## Development

```bash
git clone https://github.com/mihailorama/scrapefold.git
cd scrapefold
python -m pip install -e ".[dev]"

# Pre-commit gate (lint + type-check + offline tests)
./scripts/check.sh

# Run tests
pytest -m "not paid and not network"

# Run live smoke (network, no API keys needed)
python scripts/live_smoke.py --max-pages 5
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for engine-addition workflow and [docs/workflows/development.md](docs/workflows/development.md) for the full dev loop.

## Comparison

### Engines — price & features

Sorted cheapest-first. The **cost** column is scrapefold's internal per-1000-call estimate (`EngineCapabilities.estimated_cost_usd`) — the figure the router's budget walks against. These are coarse placeholders for routing decisions, **not** official quotes; verify against each vendor's current pricing page before relying on them.

| Engine | Type | JS | Stealth | Screenshot | Native MD | Proxy | Needs key | Free tier | Est. $/1k |
|---|---|:--:|:--:|:--:|:--:|---|:--:|:--:|--:|
| `tiktok_public` | local · social | — | — | — | — | none | no | ✓ | $0 |
| `youtube_data` | API · social | — | — | — | — | none | ✓ | ✓ | $0 |
| `wikidata` | API · social | — | — | — | — | none | no | ✓ | $0 |
| `requests` | local | — | — | — | — | none | no | ✓ | $0 |
| `scrapling_fast` | local | — | — | — | — | datacenter | no | ✓ | $0 |
| `scrapling_stealth` | local | ✓ | ✓ | — | — | datacenter | no | ✓ | $0 |
| `crawl4ai` | local | ✓ | — | ✓ | ✓ | datacenter | no | ✓ | $0 |
| `lightpanda` | local | ✓ | — | — | — | datacenter | no | ✓ | $0 |
| `obscura` | local | ✓ | ✓ | — | — | datacenter | no | ✓ | $0 |
| `clearcote` | local | ✓ | ✓ | ✓ | — | datacenter | no | ✓ | $0 |
| `shardbrowser` | local | ✓ | ✓ | ✓ | — | none | no | ✓ | $0 |
| `moli` | local | ✓ | — | — | — | none | no | ✓ | $0 |
| `fortress` | local | ✓ | ✓ | ✓ | — | datacenter | v3 | conditional | $0 per call |
| `cloakbrowser` | local | ✓ | ✓ | ✓ | — | residential | no | ✓ | $0 |
| `selenium` | local | ✓ | — | ✓ | — | datacenter | no | ✓ | $0 |
| `jina` | SaaS | ✓ | — | ✓ | ✓ | none | optional | ✓ | ~$0 |
| `keenable` | SaaS · search | — | — | — | ✓ | none | optional | ✓ | $4.00 |
| `scrapingdog` | SaaS | ✓ | — | — | — | datacenter | ✓ | ✓ | $0.50 |
| `firecrawl` | SaaS | ✓ | ✓ | ✓ | ✓ | datacenter | ✓ | ✓ | $1.00 |
| `scrapingbee` | SaaS | ✓ | ✓ | ✓ | — | residential | ✓ | ✓ | $1.00 |
| `brightdata_unlocker_sync` | SaaS | ✓ | ✓ | — | — | residential | ✓ | — | $1.50 |
| `apify_linkedin` | SaaS · site | ✓ | ✓ | — | — | residential | ✓ | ✓ | $1.50 |
| `apify_actor` | SaaS · site | ✓ | ✓ | — | — | residential | ✓ | ✓ | $1.50 |
| `cloudflare` | SaaS | ✓ | — | — | ✓ | none | ✓ | — | $1.80 |
| `anysite` | SaaS | ✓ | ✓ | — | ✓ | residential | ✓ | ✓ | $2.00 |
| `lurkapi` | SaaS · site | — | ✓ | — | — | residential | ✓ | ✓ | $0.94 |
| `sociavault` | SaaS · site | — | ✓ | — | — | residential | ✓ | ✓ | $2.00 |
| `socialfetch` | SaaS · site | — | ✓ | — | — | residential | ✓ | ✓ | $2.40 |
| `scrapecreators` | SaaS · site | — | ✓ | — | — | residential | ✓ | ✓ | $2.00 |
| `socialcrawl` | SaaS · site | — | ✓ | — | — | residential | ✓ | ✓ | $2.00 |
| `spytrend` | SaaS · ads | — | ✓ | — | — | none | ✓ | ✓ | $0 |
| `telegram` | local · social | — | — | — | — | none | no | ✓ | $0 |
| `tgstat` | SaaS · site | — | ✓ | — | — | none | ✓ | — | $2.00 |
| `telemetr` | SaaS · site | — | ✓ | — | — | none | ✓ | — | $2.00 |
| `labelup` | SaaS · site | — | ✓ | — | — | none | ✓ | — | $2.00 |
| `oxylabs` | SaaS | ✓ | ✓ | ✓ | — | residential | ✓ | trial | $2.80 |
| `outscraper` | SaaS · site | ✓ | ✓ | — | — | datacenter | ✓ | ✓ | $3.00 |
| `scraperapi` | SaaS | ✓ | — | — | ✓ | datacenter | ✓ | ✓ | $0.49–4.90 |
| `twingly` | SaaS · search | — | ✓ | — | — | none | ✓ | trial | $5.00 |
| `scrapingdog_dedicated` | SaaS · site | — | ✓ | — | — | datacenter | ✓ | — | $5.00 |
| `enrichlayer` | SaaS · site | — | ✓ | — | — | residential | ✓ | trial | $20.00 |

`SaaS · site` = ships site-specialized endpoints (LinkedIn, Google Maps, …). `SaaS · search` = query-driven search index rather than a page fetcher (the target is a search query or a blog URL). `jina`, `keenable`, and `cloakbrowser` set `requires_api_key=False`; keys are optional and raise free-tier rate limits.

### SERP APIs

The [tool picker](https://scrapefold.com/tools/) lists all 33 search engines.
For Google results with fallback, run `scrapefold search "your query" --engines google`.
The table compares specialist SERP APIs, including several in the registry.

Prices are **approximate per-1000-search published rates** and move between plan tiers — treat them as ballpark, not quotes.

| SERP API | Engines covered | Structured JSON | Geo / locale | Approx. $/1k |
|---|---|:--:|:--:|--:|
| Scrapingdog SERP | Google | ✓ | ✓ | ~$0.20–1 |
| DataForSEO SERP | Google, Bing | ✓ | ✓ | ~$0.60–3 |
| Bright Data SERP | Google, Bing, Yandex, … | ✓ | ✓ | ~$1.5 |
| Oxylabs SERP | Google, Bing, Yandex, … | ✓ | ✓ | ~$2–3.4 |
| SerpApi | Google, Bing, Baidu, … | ✓ | ✓ | ~$8–15 |

Feature axes that matter when picking a SERP API: native result parsing (titles / links / snippets / ads / PAA as JSON vs. raw HTML), localization (`geo_location` + `locale` + device), supported engines beyond Google, and async batch vs. realtime latency.

## Documentation

- [docs/README.md](docs/README.md) — full documentation index
- [docs/architecture/overview.md](docs/architecture/overview.md) — module map, data flow, escalation ladder
- [docs/conventions/golden-rules.md](docs/conventions/golden-rules.md) — invariants every engine adheres to
- [docs/migration-guide.md](docs/migration-guide.md) — migrate from a hand-rolled cascade in four passes
- [docs/tools/agent-mode.md](docs/tools/agent-mode.md) — CLI + MCP server reference
- [docs/TECH_DEBT.md](docs/TECH_DEBT.md) — known limitations and follow-up roadmap

## License

MIT. See [LICENSE](LICENSE).

> **Note:** Engine adapters are optional extras. SaaS engines require their own API keys (set via `SCRAPEFOLD_<ENGINE>_API_KEY` env vars); local engines have their own licenses — Scrapling (BSD), Crawl4AI (Apache), selenium (Apache), cloakbrowser (MIT). Scrapefold itself is MIT.
