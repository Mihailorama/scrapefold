---
purpose: "Prioritized register of known follow-up items deferred from earlier PRs."
updated: "2026-08-18"
related:
  - architecture/overview.md
  - ../CHANGELOG.md
---

# Technical debt register

Items here are known shortcuts that were accepted in earlier PRs and need
follow-up in later sprints. Each item has a P-priority, the PR that
introduced it, and the sprint where it should land.

## P1 — router-coupled items

These seven items came out of Codex round-3 review of the ladders PR
(`agentId: ae2836a633272deb6`). The structural design was approved
(Option A); these are implementation pin-downs that belong in code, not
in the ladders.py file alone.

**Post-0.3 status:**

- v0.3.0 shipped the social-normalization layer, `apify_actor`, Telegram,
  TGStat, Telemetr, LabelUp, PixelRAG, and SocialCrawl. The router still
  walks `RaceStep` entries sequentially.

**Post-0.4 (Unreleased) status: all seven items resolved** — see each item's
Resolution note. The RaceStep-coupled ones (#1, #2, #4) are resolved *for the
sequential walk*: budget-mode resets are wired, per-attempt billing implements
`sum_all` semantics for real spend, and declared race billing modes are pinned
to engine capabilities by a golden test. `winner_only`/`max` become
behaviorally distinct only when a future router cycle lands concurrent
fan-out with cancellation; `derive_budget_accounting` is the ready-made
data-driven default for that cycle. Sequential walking remains the
consumer-safe default.

### 1. `budget_mode` wiring in the router — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/router.py` — `_apply_budget_mode`, called at the
  top of the ladder step loop in `_walk_inner`.
- **Resolution:** per the sketch: `reset_user_fast_track` zeros
  `cost_usd`/`engines_tried` (fresh cost + engine-count headroom for a
  user-blessed expensive tier) but keeps `elapsed_ms` and `reclassifications`
  — a fast track must not restart the clock or re-arm the loop guard;
  `reset_fresh_session` additionally zeros `elapsed_ms` and
  `reclassifications`. `visited_site_classes` is deliberately preserved in
  both modes (loop-guard state, not budget — clearing it could re-enable
  A→B→A reclassification ping-pong). No ladder declares a non-`inherit` mode
  today, so the default walk is byte-for-byte unchanged.
- **Tests:** `tests/test_router.py` — the named
  `test_router_applies_reset_fresh_session` (max_engines exhausted by tier 1;
  the reset step still wins), its no-reset control
  (`test_router_without_budget_mode_halts_on_max_engines`), and
  `test_router_reset_user_fast_track_zeroes_cost`.

### 2. Race fan-out cost when `budget_accounting="sum_all"` — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/router.py` — the `_AttemptResult.cost_delta`
  accumulator applied by `_walk_inner` for every invoked engine; module
  docstring documents the race-billing semantics.
- **Resolution:** under the sequential race walk, **every engine that is
  actually invoked credits its cost to the walk budget** — an attempt that
  returns a blocked/suspicious page (or errors after issuing the request) was
  still billed vendor-side, so the walk counts it. That is exactly `sum_all`
  semantics and matches real spend, because sequentially every attempted
  engine truly issues its own request. `winner_only`/`max` are
  *scheduling-dependent* refinements that only diverge from `sum_all` once
  concurrent fan-out can cancel losers before they bill; the sequential walk
  deliberately does not under-count spend by honoring them early. Declared
  modes are kept consistent with engine capabilities by
  `derive_budget_accounting` + the ladder golden test (item #4).
- **Tests:** `tests/test_router.py` — the named
  `test_router_race_step_bills_all_engines_when_sum_all` (both blocked race
  members' costs deplete the budget; the next tier's cost gate then rejects
  an engine that would otherwise fit) and its headroom control
  (`test_router_race_billing_control_with_headroom`).

### 3. Per-engine `avg_response_mb` override — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/router.py` — gate 5 of `_attempt_engine`.
- **Resolution:** the router reads
  `engine_cls.CAPABILITIES.avg_response_mb_estimate` and passes it to
  `estimate_step_cost(_cost_step, avg_response_mb=engine_mb)` when building
  the per-engine cost estimate. Because billing happens per *engine attempt*
  (races are walked sequentially — see #2), each racing engine gets its own
  estimate, which supersedes the sketch's "max across the racing engines".
  Per-engine values are now set (item #5), so gb-billed browser engines are
  costed at their real session sizes.
- **Tests:** `tests/test_router.py::test_router_uses_engine_avg_response_mb_override`
  plus the per-engine value smoke tests in `tests/test_ladders.py` (item #5).

### 4. Race billing default re-examination — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/engines/base.py`
  (`EngineCapabilities.bills_failed_attempts`) +
  `src/scrapefold/ladders.py` (`derive_budget_accounting`).
- **Resolution:** `bills_failed_attempts: bool` landed on
  `EngineCapabilities` — set on all 17 per-call-billed paid engines
  (`requires_api_key and estimated_cost_usd > 0`; self-hosted zero-cost
  `maxun` correctly excluded), because a 200-with-captcha the router later
  rejects was still billed vendor-side (Codex R3-H1's argument).
  `derive_budget_accounting(engine_names)` derives a race's billing mode from
  those flags: any billed engine → `sum_all`, all-free → `winner_only`
  (unshipped names like `brightdata_*` are skipped). The dataclass default
  stays `winner_only`, but it is no longer *trusted*: the ladder golden test
  asserts every `RaceStep`'s declared mode equals the derivation — a race
  that adds a billed engine without flipping to `sum_all` now fails CI. The
  helper is also the ready-made data-driven default for the future concurrent
  fan-out cycle.
- **Tests:** `tests/test_ladders.py` —
  `test_every_race_billing_mode_matches_engine_derivation` (the golden
  snapshot over all `LADDERS`), `test_derive_budget_accounting_flags_billed_engine`,
  and `test_billed_paid_engines_declare_bills_failed_attempts` (registry-wide
  flag↔billing invariant), alongside the pre-existing
  `test_paid_linkedin_race_steps_use_sum_all_billing`.

### 5. `avg_response_mb_estimate` default per engine — RESOLVED (Unreleased)

- **Where:** Every engine file under `src/scrapefold/engines/`.
- **Resolution:** per-engine values set across the registry:
  full-browser-session engines (`selenium`, `cloakbrowser`,
  `scrapling_stealth`, `crawl4ai`, joining the already-set `pydoll`,
  `camoufox`, `pixelrag`) → **15 MB**; rendered-HTML proxy APIs
  (`scrapingbee`, `scrapingdog`, `scraperapi`, `oxylabs`) → **3 MB**;
  markdown/JSON API engines (`jina`, `firecrawl`, `serper`, `maxun`,
  `telegram`, and the social/structured vendors) → **0.5 MB**; plain-HTTP
  engines (`requests`, `scrapling_fast`) keep the conservative 2 MB default.
  Combined with #3's pass-through, gb-billed engines are now costed at
  realistic sizes.
- **Tests:** `tests/test_ladders.py` —
  `test_browser_engines_declare_nondefault_avg_response_mb` (≥ 10 MB for all
  seven browser engines) and
  `test_api_payload_engines_declare_light_avg_response_mb` (≤ 1 MB for the
  fifteen API-payload engines).

### 6. Engine-registration must populate `ENGINE_ALIASES` — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/engines/__init__.py`.
- **Resolution:** aliases are registered centrally in the lazy registry module
  (rather than per engine file — one place to audit):
  `register_alias("scrapling", "scrapling_stealth")` and
  `register_alias("apify", "apify_actor")` run at import time, and
  `get_engine()` resolves through `resolve_alias()`. The
  `brightdata_unlocker_sync` alias named in the original sketch is n/a until
  the Bright Data engine ships (item #11).
- **Tests:** `tests/test_ladders.py` —
  `test_user_facing_alias_resolves_to_default_mode` (parametrized over both
  aliases; asserts `get_engine(alias).NAME == canonical`), plus
  `test_resolve_alias_round_trip` and
  `test_register_alias_can_be_overridden_temporarily`;
  `tests/test_engine_apify_actor.py::test_registry_resolves_apify_actor_and_alias`.

### 7. Probe-cache implementation in the router — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/router.py` — `_PROBE_CACHE` + `_probe_scope_key`
  + gate 6b of `_attempt_engine`.
- **Resolution:** module-level `dict[tuple[engine_name, scope_key], bool]`
  exactly per the sketch: `scope_key` is the URL (`per_url`), the
  tldextract registered domain (`per_domain`), or `"_session"`
  (`per_session`); `PROBE_SCOPE == "none"` bypasses the cache entirely.
  Gate 6b consults the cache before `engine.probe(url)`: a cached `False`
  skips the engine without re-probing; a miss runs the probe once and stores
  the outcome keyed by scope.
- **Tests:** `tests/test_router.py::test_router_caches_per_domain_probe_across_urls`
  (two same-domain walks → exactly one probe call).

## P2 — backlog (no current blocker)

### 8. Per-instance httpx client in HTTP-tier engines

- **Plane:** SCRAPEFOLD-8 (source of truth; this entry is a mirror).
- **Where:** `engines/requests.py`, `engines/jina.py`, `engines/scrapingdog.py`, `engines/anysite.py`.
- **Status:** Each `_fetch` opens a fresh `httpx.AsyncClient`. For a 50-URL crawl that's 50 TLS handshakes + connection-pool teardowns. Flagged by Wave 2 Pack 2A efficiency review; anysite added in Pack 2B.
- **Fix sketch:** instantiate `self._client: httpx.AsyncClient` once in `__init__`, and add an `async def aclose(self)` method the router (S7) calls at walk shutdown.
- **Why deferred:** router doesn't exist yet, so there's no consumer to call `aclose()`. Adding a per-call `client.aclose()` would defeat the optimization. Land alongside S7.
- **Test:** `test_engine_reuses_client_across_calls` — instantiate engine, scrape twice, assert the same `httpx.AsyncClient` instance was used.

### 9. SDK client reuse across calls (Firecrawl, Apify, Outscraper)

- **Plane:** SCRAPEFOLD-9 (source of truth; this entry is a mirror).
- **Where:** `engines/firecrawl.py:_fetch_scrape`, `engines/apify_linkedin.py:_fetch`, `engines/outscraper.py:_fetch`.
- **Status:** Each `_fetch` rebuilds the vendor SDK client. Firecrawl's `AsyncFirecrawlApp` opens an httpx pool per instance; Apify's `ApifyClientAsync` opens an aiohttp `ClientSession`; Outscraper's `ApiClient` constructs a `requests.Session`. Per-call teardown wastes the pool.
- **Fix sketch:** cache the SDK instance on `self` after first `_fetch`. Outscraper's `requests.Session` is also a candidate for `aclose()`-style cleanup at walk shutdown.
- **Land:** S7 router work or sooner if benchmarks show it.

### 10. Sitemap / robots / BFS discovery does not escalate — RESOLVED (v0.1.1)

- **Where:** `src/scrapefold/crawler/sitemap.py`, `src/scrapefold/crawler/__init__.py`.
- **Resolution:** `discover_urls()` now accepts a `fetcher: DiscoveryFetcher` parameter. When `None` (the default for direct callers and unit tests), the legacy httpx-based path is used. When called from `crawler.crawl()`, an engine-aware fetcher built by `_make_engine_aware_fetcher(crawl_opts, pool)` wraps `scrapefold.scrape()` so sitemap.xml / robots.txt / BFS pages are fetched through the full engine ladder. A Cloudflare-protected sitemap that returns 403 to the `requests` engine now escalates to `scrapling_stealth` (or higher) and discovery yields real URLs.
- **Tests:** `tests/test_crawler_sitemap.py::TestDiscoveryFetcher` (three unit tests covering the fetcher contract) and `tests/test_crawl_site.py::test_crawl_site_discovers_via_engine_ladder` (integration test asserting `scrapefold.scrape` is invoked for `sitemap.xml`).

### 11. Dedicated geofenced fallback tier

- **Plane:** SCRAPEFOLD-19 (source of truth; this entry is a mirror). The Bright Data engine itself shipped in 0.12.0 (SCRAPEFOLD-7).
- **Progress 2026-11-01:** `brightdata_unlocker_sync` (Web Unlocker, `country`
  routing) is shipped and wired as the last step of most ladders. Still open: a
  dedicated geofenced site class / ladder that leads with residential geo
  routing (`oxylabs` / Bright Data `country`).
- **Where:** `src/scrapefold/engines/`.
- **Status:** Some geofenced targets are unreachable from US/EU IPs at the network layer (TCP timeout, not bot detection). No amount of stealth / JS rendering / fingerprint randomisation helps — the connection never completes. `oxylabs` ships residential geo routing (`ScrapeOptions.country` → `geo_location`), but the dedicated Bright Data-family fallback tier is still missing after v0.3.0.
- **Originally scoped, never shipped:** `brightdata_unlocker` and `brightdata_browser` were listed in the early README's 16-engine table; the placeholder pyproject extras were removed in `0.1.0a2` (CHANGELOG).
- **Fix sketch:** implement `engines/brightdata_unlocker.py` against Bright Data's Web Unlocker API (`https://api.brightdata.com/datacenter/zone/unlock` or equivalent). Capability: `proxy_type="residential"`, `geography=(<country_code>,)`. Wire into ladders for the geofenced site class.
- **Priority:** P2 — needed for provider redundancy and full coverage of IP-geofenced targets; Oxylabs covers the first shipped residential-geo path.

### 12. No sync wrapper that's robust to leaked event loops in the caller — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/__init__.py` — `scrape_sync(url, opts=None)` and
  `crawl_site_sync(url, opts=None, output=None, **kwargs)`, both public exports.
- **Resolution:** each call runs the async API to completion via
  `asyncio.run` on a **fresh event loop in a dedicated worker thread**
  (`_run_sync`, `ThreadPoolExecutor(max_workers=1)`), so the wrappers keep
  working even when the calling thread has a running or leaked loop — the
  Playwright-Sync-API failure mode found by phynder
  (`Mihailorama/phynder#62`, commit `ed16868`), whose 5-line workaround this
  internalizes. One deliberate deviation from the original sketch:
  `scrape_sync` takes **no `pool` parameter** — an `EnginePool` holds network
  clients bound to the loop they were created on, and each sync call uses a
  fresh short-lived loop, so a reused pool would hand out clients tied to a
  dead loop. Sync callers needing connection reuse across many URLs use
  `crawl_site_sync` (one loop spans the whole crawl, pool reuse inside) or
  the async API. Rationale documented in both docstrings.
- **Tests:** `tests/test_sync.py` (5) — the named
  `test_scrape_sync_works_inside_running_event_loop` (called from inside
  `asyncio.run(harness())`; returns a `ScrapeResult`, and the walk provably
  ran on the `scrapefold-sync` worker thread), plus plain-call, exception
  propagation, opts pass-through, and `crawl_site_sync` under a running loop.

### 13. Maxun capability ratings in README / site are unverified

- **Plane:** SCRAPEFOLD-10 (source of truth; this entry is a mirror).
- **Where:** `README.md` (Engine Comparison + Supported Engines tables), `docs/index.html` (engine card).
- **Status:** The `maxun` engine (v0.4.0) was merged without any README/site
  documentation. When the 0.4.0 release was cut (with the `serper` engine),
  maxun was added to the tables/site to keep the "27 engines" count honest,
  but its capability stars (`Static ★★★ / JS ★★★ / Stealth ★★☆ / Medium /
  Free`) were **inferred from its CHANGELOG description**, not measured.
- **Fix:** verify against a live self-hosted Maxun instance (robot replay is
  Playwright-based) and correct the ratings / strengths blurb if wrong.
- **Priority:** P3 — cosmetic doc accuracy, no code impact.

## P2 — architecture borrowed from competitors (carousel review 2026-07-18)

These three came out of a side-by-side with the market leaders (Firecrawl,
Crawl4AI, Crawlee, ScrapeGraphAI, Scrapy, pydoll, Camoufox, Trafilatura,
Katana, Selectolax). The engines worth having as engines shipped this cycle
(`pydoll`, `camoufox`, plus Trafilatura as opt-in `main_content`). What's left
are **cross-cutting architecture ideas** — layers, not engines — that the
per-engine `ScrapeEngine` abstraction doesn't cover yet. Each is scoped to slot
in without breaking the golden rules (one options schema, engines drop
unsupported opts, no vendor LLM SDK).

### 14. Crawlee-style session pool + proxy rotation ("proxy over proxy") — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/proxy.py` (`Session` + `SessionPool` +
  `build_pool_from_options`), consumed by `router.walk`; new
  `ScrapeOptions.proxy` / `ScrapeOptions.proxies` / `extra["proxy_pool"]`.
- **Resolution:** a health-scored `SessionPool` now sits *above* each engine's
  single-proxy setting — the "прокси над прокси" layer.
  `_resolve_session_pool(opts)` builds it from `opts.proxies` (per-walk) or a
  caller-owned `extra["proxy_pool"]` (crawl-spanning). Inside `_attempt_engine`,
  a proxy-capable engine (`"proxy" in SUPPORTED_OPTIONS`) that returns a blocked
  / suspicious / errored response has its session struck
  (`pool.report(session, blocked=…)`) and is **retried behind a fresh exit IP**
  (up to `extra["proxy_max_rotations"]`, default 2) before the walk escalates to
  the next tier. Sessions retire past `max_errors` (default 3, Crawlee-style)
  and heal one strike on a clean response; `acquire()` hands out the healthiest,
  least-used exit. The unified `ScrapeOptions.proxy` maps to each free stealth
  engine's native option (camoufox `proxy` dict, pydoll `--proxy-server`,
  scrapling `proxy`); vendor engines that run their own fleet simply drop it.
  The engine abstraction is untouched (engines still take one proxy) and the
  whole layer is opt-in — with no proxies configured the router path is
  byte-for-byte unchanged. Pool exhaustion never silently falls back to the real
  IP: the engine is skipped so the walk escalates to vendor unlockers instead.
- **Tests:** `tests/test_proxy.py` (12 unit tests: dedup, health-order acquire,
  strike/retire/heal, exhaustion, masking) and
  `tests/test_router.py::test_session_pool_retires_blocked_session_and_rotates_exit_ip`
  (two proxies; first blocks → second chosen on retry; blocked one retired and
  not reused), plus rotation-give-up and no-rotation-without-proxy-support, and
  per-engine `proxy`-mapping tests for camoufox / pydoll / scrapling_stealth.

### 15. Scrapy-style AutoThrottle for the crawler — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/crawler/throttle.py` (`AutoThrottle` + `host_of`),
  wired into the `crawl()` walk in `src/scrapefold/crawler/__init__.py`; new
  `ScrapeOptions.autothrottle` (+ `extra["autothrottle_*"]` tuning knobs).
- **Resolution:** `crawl()` is a *serial* walk (not the fixed fan-out the
  original sketch assumed), so the [Scrapy](https://github.com/scrapy/scrapy)
  mechanism is adopted as its core primitive — an adaptive per-host *delay*
  rather than a semaphore. When `opts.autothrottle` is set, `_build_throttle`
  constructs an `AutoThrottle`; the loop sleeps `delay_for(host)` before each
  fetch and folds `(latency, status_code)` back via `record(...)` after. Per
  host it keeps an EWMA of latency, eases the delay toward
  `ewma_latency / target_concurrency`, **never shrinks** the delay on a non-2xx
  response, and applies an explicit exponential (2×) backoff on `429` / `503`
  (and on a hard fetch failure via `failed=True`), all clamped to
  `[min_delay, max_delay]`. Pure crawler-layer change: engines, `ScrapeResult`,
  and single-URL `scrape()` are untouched, and the whole thing is opt-in
  (`autothrottle=False` → not a single `asyncio.sleep`).
- **Tests:** `tests/test_autothrottle.py` — the named
  `test_autothrottle_backs_off_on_rising_latency` (rising synthetic latencies →
  delay rises monotonically, `effective_throughput` falls), plus 429/503/failed
  backoff, never-speed-up-on-error, min/max clamp, per-host isolation, and two
  offline crawler-integration tests (delays sleep + latency/status recorded;
  no sleeps when disabled).

### 16. LLM-schema extraction (ScrapeGraphAI-shaped) via the user LLM callable — RESOLVED (Unreleased)

- **Where:** `src/scrapefold/extract.py` (`extract`, `extract_into`,
  `TextLLMCallable`, `ExtractionError`), exported from the package root.
- **Resolution:** [ScrapeGraphAI](https://github.com/ScrapeGraphAI/Scrapegraph-ai)'s
  "describe what you want, the LLM builds the extraction" hook, adopted as a
  thin helper over the **user-provided** async callable — golden rule #5's
  exact contract (`async def my_llm(prompt: str) -> str`), same injection
  pattern as `vision.py` / pixelrag's `extra["reader"]`. No vendor LLM SDK, no
  new dependency. `extract(source, schema=…, llm=…)` builds a deterministic
  prompt from the result's markdown (falling back to `text`, or a raw string
  source) + the schema — a JSON-Schema-style mapping *or* a natural-language
  field description — plus optional `instructions`; parses the reply leniently
  (code fences and surrounding prose stripped); runs a cheap dependency-free
  structural check (top-level `type` object/array, top-level `required` keys);
  and on a rejected reply **re-prompts with the failure reason fed back**
  (`max_retries`, default 1) before raising `ExtractionError` (last raw reply
  on `.raw_reply`). Content is capped at `max_content_chars` (default 150k)
  before prompting. `extract_into(result, …)` returns a frozen copy with the
  data landed in `ScrapeResult.json` + `meta["llm_extracted"]=True` — the same
  slot native structured engines (Firecrawl `/extract`, AnySite, Apify) fill,
  generalized to any engine's output.
- **Tests:** `tests/test_extract.py` (19) — the named
  `test_extract_fills_json_via_injected_llm` (stub llm; blob lands in
  `result.json`; asserts no vendor LLM module imported), plus prompt
  construction, fence/prose-tolerant parsing, self-correcting retry loop,
  structural-check rejections, truncation, and frozen-copy semantics.

### Deliberately NOT adopted

Recorded so the next reviewer doesn't re-litigate:

- **Crawlee (framework), Scrapy (framework):** whole crawling *frameworks* with
  their own engine/scheduler/pipeline model — adopting either wholesale would
  replace scrapefold's router+ladder, not extend it. We borrow their best
  *ideas* (items 14–15) instead. Crawlee is also Node.js.
- **Katana:** a Go link/endpoint-discovery crawler for pentest recon — it emits
  URLs, not cleaned content, so it's out of scope for a URL→markdown library.
  (If sitemap/BFS discovery ever needs a JS-aware endpoint harvester, revisit.)
- **Selectolax:** a faster HTML parser (Lexbor). Pure optimization — would swap
  BeautifulSoup/markdownify in `html_to_text.py` for throughput on massive
  crawls. Deferred until parsing shows up in a profile; not a capability gap.

## P3 — verification follow-ups

### 17. Twingly engine has not been exercised against the live API

- **Plane:** SCRAPEFOLD-11 (source of truth; this entry is a mirror).
- **Where:** `src/scrapefold/engines/twingly.py` (v0.6.0, PR #16).
- **Status:** The engine's contract (endpoint, `apiKey`/`q` params, XML
  envelope, error shape) is pinned from Twingly's official-but-archived
  clients and covered by 17 offline tests, but no live request has been made —
  no `TWINGLY_SEARCH_KEY` exists in any environment yet. The `blog.url:`
  operator used for URL-target routing could not be verified against current
  vendor docs (app.twingly.com requires a login), and the `$5/1k` cost
  estimate is a placeholder for "contact us" pricing.
- **Live check 2026-12-14:** the API rejects `apiKey` as empty and wants
  lowercase `apikey` (fixed in the engine). The Vault key "Twingly API key"
  then returns 401 Unauthorized, so the engine is still unverified end to end.
- **Fix:** once a trial key is provisioned, run
  `scrapefold scrape "datatera lang:en" --engines twingly` plus one blog-URL
  target; confirm the `blog.url:` routed query returns that blog's posts and
  correct `_build_query` / the cost estimate if wrong.
- **Priority:** P3 — the engine is inert without a key
  (`is_available() == False`), no impact on the rest of the library.

### 18. SpyTrend engine — only the free Meta path is live-validated

- **Plane:** SCRAPEFOLD-12 (source of truth; this entry is a mirror).
- **Where:** `src/scrapefold/engines/spytrend.py` (PR #18, fix PR #19).
- **Status:** Live-validated end-to-end against the real MCP endpoint with agent
  credentials — token (`audience` + `scope=mcp:read`) then a stateless
  `tools/call search_ads(source=meta)` returning `{analysis, data, meta,
  pagination}` via `structuredContent`. Two gaps remain: (a) no committed live
  test — validation was manual, offline mocks cover the code path; (b) the
  **`source=tiktok` path is PAID (100 tokens/row, Pro plan) and was never
  exercised**, so the response shape for TikTok rows and for the other ~26 tools
  (`get_webmaster`, `search_creatives`, `find_similar_*`, `admin_*`) is assumed
  to match, not confirmed.
- **Fix:** add a `@pytest.mark.paid` e2e that reads `SPYTREND_CLIENT_ID` /
  `SPYTREND_CLIENT_SECRET` from env and asserts `search_ads` returns `data`;
  when a Pro plan is available, run one `source=tiktok` call and confirm the
  parser still lands the payload in `.json`.
- **Priority:** P3 — the free Meta path works; the engine is inert without
  credentials (`is_available() == False`).

### Page links for downstream crawlers (SCRAPEFOLD-23)

- **Plane:** https://tasks.aiagentlbs.com/sg/browse/SCRAPEFOLD-23/ (source of truth).
- **2026-12-23:** implemented on a review branch in `result.py`, `engines/base.py`,
  `html_to_text.py`, `cache.py` and the public exports. Full checks run in CI before
  acceptance. Not released yet.
- Links are HTTP(S), absolute and deduplicated, from HTML anchors or inline Markdown.
  External links are opt-in metadata. Same-host discovery and crawl scope stay unchanged.
- Older cached records decode with an empty list until refreshed. Markdown reference
  links are not parsed. Extend the existing helper if an engine needs that format.

### Firecrawl screenshot contract (SCRAPEFOLD-75)

- **Plane:** https://tasks.aiagentlbs.com/sg/browse/SCRAPEFOLD-75/ (source of truth).
- **2026-12-23:** implemented for review in `engines/firecrawl.py`: URL, image data URI
  and base64 inputs produce plain base64. Invalid or unavailable optional images keep
  page content. `raw_html` fills missing `html`. Existing HTTP log redaction now omits
  query strings, including signed screenshot parameters.
- Consumers read `result.screenshot_b64` directly, without downloading a URL or stripping
  a data URI. Offline tests cover all forms and failure fallback. Full checks run in CI.
- No live vendor calls or release yet.

## How to add an item

1. Open a row here with **P-priority**, **where** (file/function), **status**, **fix sketch**, **test**.
2. Link the originating PR or Codex review `agentId`.
3. Move the item to `CHANGELOG.md` § Changed when shipped, deleting the row here.
