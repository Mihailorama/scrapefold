---
purpose: "High-level architecture — package layout, engine ABC, router, crawler, public API."
updated: "2026-12-29"
related:
  - ../conventions/golden-rules.md
  - ../workflows/testing.md
  - ../../CONTRIBUTING.md
---

# Architecture

## Package layout

```
src/scrapefold/
├── __init__.py          public re-exports: scrape, crawl_site, search, ScrapeOptions, ScrapeResult, ScrapeEngine
├── options.py           ScrapeOptions dataclass — single unified parameter schema
├── result.py            ScrapeResult dataclass
├── engines/
│   ├── base.py          ScrapeEngine ABC + EngineCapabilities + EngineError
│   ├── __init__.py      lazy engine registry
│   └── <name>.py        one file per engine
├── router.py            (S7) auto-select + sequential fallback chain
├── pool.py              (S7) EnginePool — engine-instance reuse across a walk
├── proxy.py             SessionPool — health-scored proxy rotation ("proxy over proxy")
├── parallel.py          (S7) run-many + LLM-judge with injected callable
├── html_to_text.py      (S2) shared HTML → text / markdown
├── url_utils.py         (S2) scan_urls, classify_url, is_technical_url, formaturl
├── crawler/             (S8) sitemap → BFS → filters → stitcher (+ throttle.py: AutoThrottle)
├── cache.py             (S8) disk-backed TTL cache
├── vision.py            optional analyze_screenshot_with_llm(callable_llm)
├── extract.py           LLM-schema extraction over the user LLM callable → ScrapeResult.json
├── citations.py         source-span pinning — ground extracted values back into the page
├── diff.py              change detection — diff two scrapes + SnapshotStore baseline
├── search/              multi-engine web search — query → RRF-fused ranked results
│   ├── api.py           search(query, opts) — concurrent fan-out + fusion
│   ├── fusion.py        reciprocal_rank_fusion — explainable per-engine scoring
│   ├── options.py       SearchOptions; types.py: SearchHit / SearchResult
│   └── engines/         SearchEngine ABC + lazy registry (serper, exa, duckduckgo)
├── cli.py               (S9) Typer entry — `scrapefold` console script
└── mcp_server.py        (S10) MCP stdio server — `scrapefold-mcp` console script
```

## Data flow — single URL

```
scrape(url, opts)
  └─ ScrapeRouter.pick_chain(url, opts.engines)
       └─ for engine in chain:
            ├─ engine._strip_unsupported(opts)        # drop opts engine doesn't know
            ├─ engine._fetch(url, stripped_opts)      # vendor-specific
            └─ on success → ScrapeResult              # uniform return
            └─ on failure → EngineError, try next
```

## Data flow — whole site

```
crawl_site(url, opts)
  ├─ crawler.sitemap.parse(url)                 # /sitemap.xml → /robots.txt → BFS fallback
  ├─ crawler.filters.apply(urls)                # drop mailto/utm/login/share/non-html
  ├─ for each url:
  │   └─ cache.get_or_fetch(url, opts)          # sha256(url)+sha256(opts) key, TTL
  │        └─ scrape(url, opts)
  └─ crawler.stitcher.write(results, output)    # one big markdown + YAML front-matter per page
```

## Engine ABC contract

Every engine subclasses `ScrapeEngine` and declares:

- `NAME: ClassVar[str]` — the registry key
- `CAPABILITIES: ClassVar[EngineCapabilities]` — what it can do
- `SUPPORTED_OPTIONS: ClassVar[frozenset[str]]` — names of `ScrapeOptions` fields it honors
- `async def _fetch(self, url, opts) -> ScrapeResult` — the vendor call

The base class handles:
- Stripping unsupported options (with DEBUG log)
- Wall-clock timing → `result.elapsed_ms`
- Uniform error wrapping → `EngineError`
- `is_available()` default — checks api_key when `requires_api_key=True`

## Unified options

A single `ScrapeOptions` dataclass passed to every engine. Examples:

```python
ScrapeOptions(language="ru", country="ru", render_js=True, stealth=True, wait_ms=8000)
```

Engines silently drop fields they don't honor — same call site works for Scrapingdog (TLD-routed proxy), Firecrawl (Accept-Language header), ScrapingBee (`country_code`), Jina (no-op).

Full adapter matrix: see `CONTRIBUTING.md` § "Add an engine" once filled in by each engine PR.

## Result formats — text / markdown / html / json

`ScrapeResult` carries four format slots, populated independently:

| Field | Always set? | Source |
|---|---|---|
| `text` | ✅ yes | Always, post-converted from whichever native form |
| `markdown` | ✅ yes | Always, engine-native or post-converted from HTML |
| `html` | optional | Only when an engine returned HTML (most browser engines) |
| `json` | optional | Only when an engine returned structured data natively or via an injected reader (Firecrawl `/extract`, AnySite endpoints, Apify actors, PixelRAG VLM/OCR tile reader) |
| `social` | optional | Best-effort normalized `Profile` / `Post` / `Comment` (see `scrapefold.social`) when a social engine recognised the payload. A convenience view over `json`; the raw payload stays in `json` and on each entity's `.raw`. |

`ScrapeOptions.output_format` is a **hint** to the engine about which native form is cheapest to produce — `auto` lets the engine choose. The hint does not gate which slots are filled: an HTML-returning engine still produces `text` and `markdown` via post-conversion regardless of the hint.

```python
res = await scrape(url, opts=ScrapeOptions(output_format="markdown"))
res.text       # always
res.markdown   # always
res.html       # may be None
res.json       # None unless the engine extracts structured data

# Uniform access
res.get_format("markdown")
res.get_format("json")  # raises ValueError if not "text|markdown|html|json"
```

For *structured extraction* (passing a JSON schema and getting native JSON back), engines that support it accept an `extra={"schema": {...}}` key. Engines that don't support structured extraction fill `json=None` and the call falls back to text/markdown/html.

Visual extraction follows the same no-vendor-SDK rule: `pixelrag` captures
tiles with local `pixelshot`, then an injected `pixelrag_reader` callable can
turn those tiles into markdown/text and per-tile JSON.

## Anti-bot escalation — per-site-class ladders

The router does not walk a universal T0-T5 chain. Each `SiteClass` (33 classes: LinkedIn family, Amazon, social incl. Telegram/VK/Max, SERP, Cloudflare/Datadome/Akamai/PerimeterX, paywall, government, `static_general`, …) has its own ordered **ladder** of `SequentialStep` and `RaceStep` entries. The mapping lives in `src/scrapefold/ladders.py`; the router (S7) consumes it.

### Data shape

```python
# src/scrapefold/ladders.py
SiteClass = Literal["linkedin_profile", "amazon_product", "cloudflare_protected", ...]

@dataclass(frozen=True)
class SequentialStep(_StepBase):
    engine: str

@dataclass(frozen=True)
class RaceStep(_StepBase):
    engines: tuple[str, ...]
    winner_policy: Literal["first_non_suspicious", "first_complete", "highest_text_length"]
    cancel_policy: Literal["cancel_immediately", "cancel_with_grace", "let_finish"]
    cancel_grace_ms: int
    budget_accounting: Literal["winner_only", "sum_all", "max"]

LadderStep = Union[SequentialStep, RaceStep]
LADDERS: dict[SiteClass, tuple[LadderStep, ...]]
```

Race semantics are encoded as data on the step, not as router convention.

### URL classification

`classify_url(url)` walks an ordered `URL_PATTERNS` table (specific-first) and returns a `SiteClass`. The fallback for unknown URLs is `"static_general"` which uses the general ladder. Response-content reclassification (Cloudflare challenge page, Datadome cookie, …) is driven by `SIGNATURES` consumed in `detection.py` (S2). A 22-row `GOLDEN_CORPUS` constant pins URL→class behavior; the parametrized test `test_url_classification_golden_corpus` makes any regex reorder regression visible.

### General ladder (for `static_general`)

For general pages, Requests and Impersonate run first with eight seconds each, except in `copy_first`. The last recognized HTTP failure selects a row in `ladders.ROUTES` (SCRAPEFOLD-97). Each subsequent attempt gets up to 25 seconds within the remaining page budget.

| Reason | Balanced fallbacks in order | Free fallbacks in order |
|---|---|---|
| Block or known protection | Exa, Jina, Firecrawl, Bright Data, Serper, Keenable | Jina, Scrapling Stealth, Camoufox, Keenable |
| Robot check (202) | Exa, Jina, Scrapingdog, Keenable | Jina, Scrapling Stealth, Camoufox, Keenable |
| Certificate verification | Selenium, Crawl4AI, Exa, Serper, Keenable | Selenium, Crawl4AI, Scrapling Stealth, Keenable |
| No connection | Jina, Bright Data, Serper, Keenable | Jina, Keenable |
| Read timeout or server error | Crawl4AI, Scrapingdog, Jina, Serper, Keenable | Crawl4AI, Selenium, Jina, Keenable |
| Script shell or other failure | Lightpanda, Crawl4AI, Exa, Jina, Scrapingdog, Serper, Keenable | Lightpanda, Crawl4AI, Jina, Keenable |

`fast` follows the HTTP pair with Exa, Jina and Keenable. For certificate errors it uses Selenium, Exa and Keenable instead.
`quality` inserts all remaining live engines before Keenable. When Keenable can still run, the router reserves eight seconds for it. Wayback remains the final optional fallback.
`copy_first` starts with indexed Exa and Keenable, then resumes the balanced walk without repeating those providers.

The static general ladder lists the engines available to `quality`. The [mode guide](../tools/agent-mode.md#ladder-modes) covers overrides and archive fallback. The default `max_engines` is 24. Missing packages, credentials and browser builds do not consume slots.

Install the paired Camoufox build separately with `python -m camoufox fetch`.
The engine skips missing builds without downloading during a scrape.
Set `extra={"camoufox_executable_path": "/path/to/browser"}` to supply a binary directly.
Scrapefold disables Camoufox usage telemetry when supported. To enable it, pass `extra={"camoufox_telemetry": True}`.

Without a proxy, a DNS failure gets one retry with the other www spelling. If neither name resolves, the walk ends.
If both local HTTP engines fail to connect, the router skips local browsers. If one remote live reader also cannot connect, only copies and archives remain eligible.
A local 404 or 410 can be a block. After Requests returns one, the router tries Impersonate, one available free browser, Jina and at most one paid provider.

### LinkedIn (specialized — never starts with `requests`)

LinkedIn ladders skip plain HTTP. They start with Scrapingdog's dedicated JSON endpoint (the one ai-utils routes these URLs to, AIDE-164), then try paid vendor-specific endpoints sequentially. Example for `linkedin_profile`:

```python
(
    SequentialStep(engine="scrapingdog_dedicated", cost=0.005),
    RaceStep(engines=("enrichlayer", "apify_linkedin", "anysite", "scrapingdog", "exa"),
             budget_accounting="sum_all"),
    SequentialStep(engine="brightdata_unlocker_sync", cost=0.0015),
)
```

`test_linkedin_never_starts_with_requests` enforces the no-plain-HTTP rule across all five LinkedIn classes.
Exa uses public people/company search defaults for LinkedIn profile/company URLs; Sales Navigator remains outside the automatic Exa path.
EnrichLayer serves person/company/school/job profiles as Proxycurl-compatible structured JSON (`ENRICHLAYER_API_KEY`); it joins the `linkedin_profile`, `linkedin_company` and `linkedin_job` races but has no post or Sales Navigator endpoint.

### Difficulty classes

`cloudflare_protected` / `datadome_protected` / `akamai_protected` / `perimeterx_protected` are reached via response-signature reclassification (counter `WalkBudget.reclassifications`, capped at 3). They lead with stealth-browser races (`cloakbrowser`, `obscura`, `scrapling_stealth`) — never plain `requests`.

### Multi-mode engines = distinct registry names

Bright Data Unlocker has two modes; Scrapling has two modes. Rather than carry a mode toggle on each call, the registry treats them as distinct engines:

- `brightdata_unlocker_sync` / `brightdata_unlocker_async`
- `scrapling_stealth` / `scrapling_fast`

User-facing aliases live in `ENGINE_ALIASES` (e.g. `opts.engines=["scrapling"]` resolves to `scrapling_stealth`). The benefit: `WalkBudget.engines_tried` is a set of unambiguous names — no engine instance gets retried in a different mode without an explicit alias.

### Walk-time contracts (pure functions)

The router consumes three pure functions from `ladders.py`:

```python
is_step_allowed(step, policy) -> tuple[bool, str | None]
check_budget(step, walk, *, timeout_s, max_engines, max_cost_usd) -> None
                                                                # raises BudgetExceeded
_estimate_step_cost(step, avg_response_mb=2.0) -> float
```

`is_step_allowed` enforces `Policy(paid_allowed, legal_constraints_blocked, geography_required)`. `check_budget` accounts for **race fan-out** in the engine-count ceiling so a 3-engine race cannot start with only 1 engine slot remaining. `_estimate_step_cost` converts `(estimated_cost_usd, billing_unit)` into a per-call USD figure — `gb` billing scales with `avg_response_mb`.

### Default policies

`DEFAULT_POLICY: dict[SiteClass, Policy]` holds class-level overrides. `government` ships with `paid_allowed=False` so commercial scraping APIs are skipped unless the caller explicitly opts in.

### "Suspicious content" detection

`scrapefold/detection.py` (S2) owns the heuristics (text length < `min_text_chars`, anti-bot phrases, `<noscript>`-dominant body, mostly-`<script>` body). The router calls `detection.is_suspicious(result)`. On `True` it runs `detection.reclassify_from_response()` over the blocked result's body, `meta["headers"]`, `meta["cookies"]` and status. On a vendor match it switches to that class's ladder; engines already tried stay deduped, and a class already visited is never re-entered. Otherwise it advances to the next step.

### Proxy rotation — "proxy over proxy"

`scrapefold/proxy.py` adds a health-scored `SessionPool` **above** each engine's own single-proxy setting. When the caller passes `opts.proxies=(…)` (or a crawl-spanning `extra["proxy_pool"]`), `router._resolve_session_pool` builds the pool once per walk. Before invoking a proxy-capable engine (`"proxy" in SUPPORTED_OPTIONS`), the router `acquire()`s the healthiest exit and threads it into the unified `opts.proxy`; after the call it `report()`s the outcome (`is_suspicious` / error → a strike). A blocked response triggers a **retry of the same engine behind a different exit IP** (up to `extra["proxy_max_rotations"]`, default 2) *before* escalating to the next, more expensive tier — the cheap win for datacenter/residential fleets. Sessions retire past `max_errors` (default 3) and heal one strike on a clean response. The engine abstraction is untouched (engines still take one proxy; the pool owns which), and the layer is fully opt-in — no proxies configured means the router path is unchanged. Pool exhaustion skips the engine rather than silently leaking the real IP, so the walk escalates to a vendor unlocker instead.

### AutoThrottle — adaptive crawl politeness

`scrapefold/crawler/throttle.py` adds a Scrapy-style per-host `AutoThrottle` controller for `crawl()` with serial page fetching. It holds no sockets: the loop sleeps `delay_for(host)` before each page fetch and calls `record(host, latency_s=…, status_code=…)` after. Per host it keeps an EWMA of response latency, eases the delay toward `ewma_latency / target_concurrency` (`new = (current + target) / 2`), **never decreases** the delay on a non-2xx response, and applies an explicit exponential (2×) backoff on `429` / `503` — or on a hard fetch failure (`failed=True`, engine ladder exhausted) — all clamped to `[min_delay, max_delay]`. Enabled with `opts.autothrottle=True`; tuned via `extra["autothrottle_target_concurrency" | "start_delay" | "max_delay" | "min_delay"]`. Fully opt-in and crawler-local: with `autothrottle=False` the loop never sleeps, and engines / `ScrapeResult` / single-URL `scrape()` are untouched. Keeps a large crawl from hammering a slow or rate-limiting origin (and inviting the blocks the stealth engines were added to dodge).

### LLM-schema extraction — the `ScrapeResult.json` slot for any engine

`scrapefold/extract.py` generalizes the structured-`json` slot (natively filled by Firecrawl `/extract`, AnySite, Apify) to *any* engine's output, ScrapeGraphAI-style — without ever importing a vendor LLM SDK (golden rule #5). The caller injects `async def my_llm(prompt: str) -> str`; `extract(source, schema=…, llm=…)` builds a deterministic prompt from the result's markdown (falling back to `text`, or a raw string) plus the schema — a JSON-Schema-style mapping *or* a natural-language description of the wanted fields — parses the reply leniently (code fences / surrounding prose tolerated), applies a cheap dependency-free structural check (top-level `type` object/array, top-level `required` keys), and re-prompts with the rejection reason fed back (`max_retries`) before raising `ExtractionError`. `extract_into(result, …)` returns a frozen copy with `json` populated and `meta["llm_extracted"]=True`. Content is capped at `max_content_chars` (default 150k) before prompting.

### Stopping rules — preventing overkill

The walk stops when any of:

| Rule | Default ceiling | Override |
|---|---|---|
| Step returns a non-suspicious response | — | `opts.extra["accept_first_success"]=False` to keep trying |
| `walk.elapsed_ms / 1000 >= opts.timeout_s` | 60 s | `opts.timeout_s=N` |
| `walk.cost_usd + step_cost > max_cost_usd` | 0.05 USD | `opts.extra["max_cost_usd"]=N` |
| `len(walk.engines_tried) + step_fanout > max_engines` | 24 | `opts.extra["max_engines"]=N` |
| `walk.reclassifications >= MAX_RECLASSIFICATIONS` | 3 | (class invariant) |
| Explicit `opts.engines=[…]` was passed | — | router uses only that list |

A typical scrape of a friendly site costs one `requests` call (~200 ms, $0). The full ladder runs only for hostile sites.

### Page concurrency and free engine races

`crawl_site(root, concurrency=4)` reserves a page slot for each pending BFS
request. The crawler expands links in queue order and stores final fetch
outcomes by discovery index. It drains page workers before closing the shared
engine pool. After HEAD validation and a disk cache miss, the crawler can
reuse a successful HTML response from discovery for the exact requested URL.
Only the `requests` engine checks redirect scope on every GET hop. Polite mode
and AutoThrottle keep their serial fetches and skip this reuse.

On cancellation, Scrapling finishes startup before closing the driver. Its
page load remains cancellable. Selenium skips navigation if cancelled during
launch. A WebDriver call already in progress can still take its full timeout
because the worker must finish the call and quit Chrome before returning.

Time, cost and engine-count budgets apply to each URL walk, so pages
fetched in parallel cost no more than serial ones. Paid and mixed steps run in
order so an early success avoids later charges. A free `winner_only` step
can race when the whole group fits the remaining engine count, the walk
uses neither polite mode nor proxies, and the router isn't confirming a
missing page. The first usable response cancels the other attempts. When
all fail, the longest elapsed time counts against the walk and the router
checks blocked responses in ladder order. Explicit engine lists stay serial.

## Beyond scrape/crawl — search, citations, change detection

Three capabilities sit alongside the scrape/crawl core. Each is pure Python (no
new dependency) and follows the same "inject, don't import" and
"deterministic + testable" principles as the rest of the library.

### Multi-engine search (`scrapefold.search`)

`await search(query, opts)` is a query→results primitive parallel to `scrape`.
It fans out to several SERP engines concurrently and merges their ranked lists
with **Reciprocal Rank Fusion** (`fusion.py`): a hit at 0-based position `i`
contributes `1 / (k + i + 1)` to its URL's score (`k=60` default). URLs are
deduped by a normalized key (lowercased scheme+host, trailing slash and
`utm_*`/`fbclid`/`gclid` dropped), and each `SearchResult` carries a
`score_breakdown` (per-engine contribution) and `consensus` count — the
explainability the subsystem exists to provide. Search engines have their own
`SearchEngine` ABC and lazy registry, mirroring the scrape side; `serper` and
`exa` need keys, `duckduckgo` is the keyless default. Engines that error are
skipped; `search()` fails only if every engine fails. RRF is deterministic and
unit-tested in isolation; no ML, no vendor LLM SDK.

### Source-span citation pinning (`scrapefold.citations`)

`find_citations(source, data)` walks an extracted JSON value and locates each
leaf back in the source text — exact substring first, then a whitespace/case
normalized match whose offsets are mapped back onto the *original* text —
returning a byte-range `Span` per value (or `None` when absent, a grounding red
flag). `cite_result(result)` grounds `result.json` against its own content;
`extract_into(..., cite=True)` stores a JSON-safe `CitationReport` (paths,
spans, `coverage` fraction) under `meta["citations"]`, so grounding survives
the disk cache. Purely lexical — it proves a value appears in the source, the
signal a downstream agent uses to distrust an invented value.

### Change detection (`scrapefold.diff`)

`diff_results` / `diff_text` compare two scrapes of one URL on `text` or
`markdown` via stdlib `difflib`, returning a `ContentDiff` (changed flag,
`[0,1]` similarity, added/removed lines, unified diff) with
whitespace-normalization and a tunable similarity `threshold`. `SnapshotStore`
persists the latest `ScrapeResult` per URL (no TTL, reusing the cache's
serialization); `check_for_changes(url, store=…)` scrapes now, diffs against
the stored baseline, saves the new snapshot, and returns the diff (`None` on
the first run) — the loop a scheduled monitor runs.

## Two console scripts

- `scrapefold` — Typer CLI (single-URL scrape, site crawl, introspection)
- `scrapefold-mcp` — MCP stdio server (six tools including web search and cited answers) — for Claude Code / Cursor / agents

## See also

- [Golden rules](../conventions/golden-rules.md) — invariants
- [Testing](../workflows/testing.md) — marker strategy
- [Agent mode](../tools/agent-mode.md) — machine-parseable output
