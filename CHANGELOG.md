# Changelog

All notable changes to this project will be documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versioning follows [SemVer](https://semver.org/).

## [Unreleased]

### Added

- Find and verify [work email addresses](docs/enrichfold/emails.md) with `find_email`, `verify_email` or `scrapefold email`. Paid lookups require explicit opt-in (SCRAPEFOLD-124).

### Fixed

- `scrapefold doctor` names the command that installs the browser `scrapling_stealth` needs: `patchright install chromium`. `scrapling install` fetches a different build, and the engine then reported `missing_browser` (SCRAPEFOLD-96).

## [0.23.1] - 2027-01-02

Fixes for the MCP `scrape_url` tool, `scrapling_stealth` on pages that keep loading data, and slow default search.

### Fixed

- Default web search cancels pending engines once five seconds have passed and at least three engines have returned hits. Jina search now skips page content (SCRAPEFOLD-139).
- `scrapling_stealth` waits at most 10 seconds for the network to go idle. Pages that keep loading data, such as Amazon and Walmart, ran into the timeout although they had opened. Pass `wait_until="networkidle"` to wait for the full timeout (SCRAPEFOLD-96).
- The MCP tool `scrape_url` works again on plain pages. It failed on every page opened by the `requests` engine (SCRAPEFOLD-142).
- Anubis challenge pages served with status 200 no longer count as opened pages. Articles that mention Anubis paths still do (SCRAPEFOLD-96).
- The anti-bot benchmark recognizes the real Coinbase, Idealista and Coles pages in any language or layout (SCRAPEFOLD-96).

## [0.23.0] - 2026-12-31

Google Maps search without a key or a browser, faster page conversion, LeadOcean search and stealth browsers that can run in a real window.

### Added

- Search Google Maps without a key or browser with `find_places(provider="google")` or `scrapefold places --provider google`. The free route includes hours and status when available and can fall back to Playwright. Browser results now include review counts across languages (SCRAPEFOLD-140).
- Run `pydoll` and `scrapling_stealth` in a browser window with `SCRAPEFOLD_HEADED=1` when a display is available (SCRAPEFOLD-94).
- Add opt-in [LeadOcean](docs/enrichfold/people-search.md#leadocean) people and company search, enrichment, free counts and record usage reporting (SCRAPEFOLD-105).

### Changed

- Speed up HTML-to-Markdown and plain-text conversion with a single Lexbor parse across engines (SCRAPEFOLD-27).

### Fixed

- `pydoll` now reports the page's HTTP status, so the ladder moves on from its 403 block pages instead of returning them. Skyscanner's captcha page, served with 200, is recognized by its text (SCRAPEFOLD-106).

## [0.22.0] - 2026-12-30

An HTTP mode for the MCP server, parallel crawls, free follower counts, file downloads, five more search engines and a public engine comparison.

### Added
- Compare and select every search engine in [Tools](docs/tools/index.html#comparison) with prices and free allowances. Update Google fallback order and cost estimates (ENRICHFOLD-39).
- Search with Octen, the Perplexity Search API and Firecrawl Search. Octen joins the default search when `OCTEN_API_KEY` is set. `perplexity` and `firecrawl` run only when named, so existing keys add no paid calls (SCRAPEFOLD-104).
- Reuse HTTP connections for same-origin pages in `scrape_many` and `crawl_site` with `requests` and `impersonate` (SCRAPEFOLD-8).
- Add [`fetch_file()`](README.md#download-a-file) for size-limited public downloads with file bytes, content type, final URL and a sanitized filename (SCRAPEFOLD-25).
- Add free TikTok, YouTube Data API and Wikidata follower counts with account checks, source URLs and observation dates (SCRAPEFOLD-29).
- Serve free `scrape_url` calls over [authenticated, stateless HTTP](docs/tools/mcp-http.md) with public-IP pinning and isolated rendering (SCRAPEFOLD-103).
- Fetch up to four pages concurrently in `crawl_site` (set `concurrency=1` for serial pages) and cancel losing free engines in eligible ladder races (SCRAPEFOLD-6).
- Search Bing with `--engines serpapi_bing` and `SERPAPI_API_KEY`. It runs only when named (ENRICHFOLD-39).
- Add `SearchResult.published_at` and [`ground_value`](docs/enrichfold/README.md#ground-a-value-in-search-results) to trace a value to its best-ranked source and count supporting results (ENRICHFOLD-6).
- Bundle a [changedetection.io fetcher](docs/integrations/changedetection.md) with Scrapefold for HTML watches with local HTTP fallback and optional JavaScript rendering (SCRAPEFOLD-45).
- Add opt-in Clearcote, ShardBrowser, Moli and Fortress engines, bringing the fetch registry to 53. `SCRAPEFOLD_EXTRA_ENGINES` adds free browsers on one host. The default ladder is unchanged. See [licences and screening results](docs/optional-browsers.md) (SCRAPEFOLD-95).
- Add opt-in LurkAPI keyword search for X posts and Instagram Reels in Enrichfold (ENRICHFOLD-26).
- Find candidate LinkedIn profiles by role, company, location or keywords with [`search_people`](docs/enrichfold/people-search.md) (ENRICHFOLD-13).
- Report per-engine timing, errors, hit counts and known costs in `search_detailed()` and `enrichfold search --json` (ENRICHFOLD-4).

### Fixed
- Make the README custom engine example runnable offline with the current API (SCRAPEFOLD-79).
- Keep page content and log a warning when Firecrawl returns a malformed screenshot URL (SCRAPEFOLD-76).
- Crawl boilerplate removal now skips past a short, unique page title to remove repeated navigation links while keeping the title (SCRAPEFOLD-31).
- `serpapi_yandex` no longer returns `yabs.yandex.ru` ad links as organic results (ENRICHFOLD-39).
- Apify now selects the right Instagram content for post, reel, profile and tagged URLs. Empty and error-only datasets trigger fallback and report the reason (SCRAPEFOLD-73).
- Firecrawl no longer fails when the ladder leaves it a fractional time budget: the timeout goes out as a whole number of milliseconds (SCRAPEFOLD-101).

## [0.21.0] - 2026-12-28

One package again: `pip install scrapefold` contains both `scrapefold` and `enrichfold`, with all four commands and one version. The separate `enrichfold` distribution on PyPI stops at 0.15.1 (SCRAPEFOLD-67).

If you installed `enrichfold` yourself, remove it before upgrading: `pip uninstall enrichfold` or `uv tool uninstall enrichfold`. When Scrapefold 0.20.1 brought it in, upgrading replaces its files. Uninstalling the leftover `enrichfold` entry afterwards deletes them, so then run `pip install --force-reinstall --no-deps scrapefold`.

### Added

- Batch outcomes carry `requested_url`, and Crawl4AI reports the response status, so a rendered 404 page no longer counts as a success (SCRAPEFOLD-97).

- Stream completed pages and failures with `scrape_many` or `scrapefold batch FILE`, with bounded lazy intake, separate HTTP, browser and provider limits and per-run cooldowns (SCRAPEFOLD-97).

- Choose a general fetch ladder by mode and failure reason, now including Selenium and Serper. Fast mode tries local HTTP first. General routes request live Exa content, label crawled and cached results, and reserve eight seconds for an available Keenable fallback. Copies support an age limit (SCRAPEFOLD-97).

- Share accepted pages across processes with the optional `scrapefold[s3]` cache, background pack uploads and byte-range reads (SCRAPEFOLD-88).

- Pace Keenable fetches and Jina Reader calls across threads, with optional cross-process coordination via `polite_state_dir` (SCRAPEFOLD-86).

- Share polite fetch deadlines across Unix processes with `polite_state_dir` and reschedule long waits with `polite_max_wait_s` and `PoliteWaitTooLong` (SCRAPEFOLD-85).

- Opt into robots.txt checks, shared per-domain pacing and Retry-After backoff with `ScrapeOptions(polite=True)` for Requests, single-page scrapes and crawls (SCRAPEFOLD-84).

- Add Adyntel and Keys.so ad reports, Yandex advertiser INN extraction and company cards with field sources from EGRUL, Rusprofile and Kontur.Focus (SCRAPEFOLD-72).
- Extract item cards from paginated Russian classifieds listings (SCRAPEFOLD-69).
- Route Russian sites through a configured RU proxy and existing geo-aware providers (SCRAPEFOLD-19).
- Add `scrapefold monitor` to create, list and delete Firecrawl monitors and read checks and page diffs (SCRAPEFOLD-80).
- Support Reddit OAuth for posts and top comments when Monid is unset (SCRAPEFOLD-68).
- Add Monid catalog discovery, price checks, run polling and opt-in Reddit search with comments (SCRAPEFOLD-77).
- Add SproutsData company and person lookups with cost receipts and opt-in document search (SCRAPEFOLD-74).

- Allow explicitly named readers after polite Requests, expose structured router attempts alongside failure strings and support per-call keyless Jina with `extra={"jina_keyless": True}` (SCRAPEFOLD-87).

Enrichfold 0.15.1 (2026-12-19) ships both `ask` changes below. They are part of this package now (SCRAPEFOLD-67).

### Added

- Return absolute, deduplicated page links in `ScrapeResult.links`, honor `include_links` / `include_external_links`, preserve links in cache and JSON, and export the existing same-host `discover_urls` function. Returning external links does not expand crawl scope (SCRAPEFOLD-23).

### Fixed

- Requests and Impersonate give network callbacks time between page conversions during concurrent fetches. Waiting to parse and parsing no longer consume the fetch timeout (SCRAPEFOLD-97).

- Reject short error pages and JSON error responses. General HTTP readers now allow five seconds to connect, route connect and read timeouts separately, and treat a 404 paired with a 401, 403 or 429 as a block (SCRAPEFOLD-97).

- Try available local engines and keyless Jina before paid providers on general pages. Reserve half the timeout for remote readers, reject short proxy errors, and limit paid checks for missing pages. Python callers now load private provider keys and polite fetches can use the default ladder after robots approval (SCRAPEFOLD-93).

- Follow polite page and robots.txt redirects between a bare host and its `www` alias while checking each destination’s robots rules (SCRAPEFOLD-92).

- Bound trickling responses with a total fetch deadline, excluding pacing waits. Requests caps decoded page bodies at 20 MiB by default, configurable via `extra["max_body_bytes"]` (SCRAPEFOLD-91).

- Accept screenshot-only results in the engine walk and S3 cache while still rejecting HTTP 202 and error responses (SCRAPEFOLD-90).

- Retry provider HTTP 429 and 503 responses twice within the remaining budget. Report Jina target errors and CAPTCHA warnings as failed attempts and continue to the next engine (SCRAPEFOLD-86).

- Skip text and Markdown conversion for `output_format="html"` in Requests and Lightpanda while still detecting blocks and JS shells (SCRAPEFOLD-82).
- Allow same-host redirects across standard HTTP and HTTPS ports. Report rejected redirect targets in browser engine errors and on `AllEnginesFailed.target` (SCRAPEFOLD-83).

- Request Flowda’s `raw_html` format for HTML and text extraction and retry short rate limits once (SCRAPEFOLD-81).

- Normalize Firecrawl screenshot URLs, image data URIs and base64 into plain `screenshot_b64`, preserve page content if the optional image fails, and use `raw_html` when `html` is absent. HTTP request logs omit signed URL queries (SCRAPEFOLD-75).

- `ask --engine openai` no longer sends `temperature`, which current OpenAI models reject with HTTP 400 (SCRAPEFOLD-67).

### Changed

- `ask` now has a default model for every engine: `gpt-6.3-astra` for OpenAI, `openai/gpt-6.3-astra` for OpenRouter and `grok-4.7` for Grok. Perplexity (`sonar`) and Gemini (`gemini-4-neon`) are unchanged (SCRAPEFOLD-67).

## [0.20.1] - 2026-12-18

### Fixed

- Separate file ownership between Scrapefold and Enrichfold. Scrapefold now depends on Enrichfold 0.15.x, which owns `enrichfold/` and both Enrichfold commands (SCRAPEFOLD-67).
- Upgrading from Scrapefold 0.20.0 can remove the newly installed Enrichfold files when pip removes the old wheel. After the upgrade, restore them with `python -m pip install --force-reinstall --no-deps enrichfold==0.15.0` (SCRAPEFOLD-67).

## [0.20.0] - 2026-12-18

### Added

- Bundle Enrichfold in the Scrapefold wheel, preserving both Python namespaces and both sets of console scripts. Add `scrapefold search`, `ask`, `places`, the `search` and `ask` MCP tools, and Python exports for answers, places and website contacts (SCRAPEFOLD-67).
- Add web-only Grok answers with streamed citations and Exa receipts that distinguish unknown cost from zero, including on empty searches (SCRAPEFOLD-67).

### Changed

- Both CLIs and MCP servers load private Scrapefold settings first and fill missing keys from the legacy Enrichfold file. Environment variables take precedence (SCRAPEFOLD-67).

## [0.19.0] - 2026-12-18

### Added

- `impersonate` engine: plain HTTP with Safari's TLS fingerprint (curl_cffi), then a retry as
  the Slack and Facebook/iMessage link-preview bots when the answer looks like a block page.
  No browser, no API key. Sits right after `requests` in the general, news, government,
  e-commerce and Telegram ladders, leads the Cloudflare/DataDome/Akamai/PerimeterX ladders and
  the free part of the Amazon ladders, and races in the Reddit step. New `impersonate` extra,
  also pulled by `mcp`. `opts.extra["impersonate_fallbacks"] = False` skips the preview
  retries. Approach from Belluxx/sharp-search (MIT) (SCRAPEFOLD-17).
- `scripts/bench_antibot.py`: 61 pages in 10 protection groups, same corpus and pass
  rule as sharp-search, reports pass rate, median fetch time and peak memory (SCRAPEFOLD-17).
- `flowda` engine (Flowda extract API, `FLOWDA_API_KEY`): live Markdown, `stealth` turns on
  the vendor's escalation. Passed 37 of the 61 bench pages alone, 17 of them missed by the free
  ladder. Joins the paid race in the general and anti-bot vendor ladders (SCRAPEFOLD-17).
- `lurkapi` reads LinkedIn: company page, company posts, member profile and job
  (1 credit each). It runs in the LinkedIn ladders right after Scrapingdog's
  dedicated endpoint. Company slugs with a dot are refused, LurkAPI's validator
  rejects them (SCRAPEFOLD-33).
- Site: a social-data API comparison table with vendor-page prices, checked
  2026-12-11, marked under construction (SCRAPEFOLD-63).

### Fixed

- Detection now flags four block pages that the bench showed being returned as real content:
  PerimeterX press-and-hold ("Robot or human?"), Imperva "Pardon Our Interruption" and
  "Incapsula incident ID", and the Fastly/JSTOR "Client Challenge" (SCRAPEFOLD-17).
- Paid unblockers are now reached on protected pages. Free browser steps in the general and
  vendor ladders are capped at 15 s each (new `max_timeout_s` on ladder steps), and every
  engine call gets a hard deadline, so a hung browser no longer eats the 60 s walk. The
  Cloudflare/DataDome/Akamai/PerimeterX ladders end in a Firecrawl / Bright Data / ScrapingBee
  race, and Bright Data joined the general paid race. Detection also flags the Akamai
  "Powered and protected by" page, "It needs a human touch", DynamoDB throttling pages and
  Scrapingdog's Google refusal (SCRAPEFOLD-44).
- pydoll and camoufox no longer fail to start on a busy host: their browser launch window
  follows `timeout_s` instead of the libraries' fixed 10 s and 30 s (SCRAPEFOLD-44).
- `scrapecreators` and `lurkapi` send a `User-Agent`: LurkAPI's Cloudflare
  answers 403 (error 1010) to library default agents (SCRAPEFOLD-33).

## [0.18.2] - 2026-12-14

### Fixed

- The engine's own "failed for" warning also masks API keys in the URL. 0.18.1
  masked the error message but this log line still printed the raw exception
  (SCRAPEFOLD-66).

## [0.18.1] - 2026-12-14

### Fixed

- Engine errors no longer print API keys. A failed request to a vendor that takes the
  key in the URL (Twingly, Scrapingdog, ScraperAPI, Oxylabs) used to quote the full
  URL, key included, in the "all engines failed" message (SCRAPEFOLD-66).
- Twingly sends its key as `apikey`. The API rejected `apiKey` as empty, so the engine
  never authenticated (SCRAPEFOLD-66, SCRAPEFOLD-11).

## [0.18.0] - 2026-12-13

### Added

- `scrapefold actor search|info|run|status|items`: search the Apify Store, read an
  actor's input schema, start a run (`--input '<json>' --wait N`), and fetch dataset
  items by dataset or run id. Plain REST, so no `apify` extra is needed. Replaces the
  Apify MCP for agents (SCRAPEFOLD-65).
- `APIFY_TOKEN` is accepted wherever `APIFY_API_TOKEN` was (SCRAPEFOLD-65).

## [0.17.0] - 2026-12-13

### Added

- `scrapefold fetch <url> [--provider a,b] [--json]`: one page as clean markdown with
  the automatic fallback ladder, an agent example in `--help`. `--provider` is also
  accepted by `scrape` (SCRAPEFOLD-64).
- Keys from a private env file, `~/.config/scrapefold/env` or `SCRAPEFOLD_ENV_FILE`,
  read by the CLI and the MCP server. Environment variables win. A file readable by
  group or others is ignored with a warning (SCRAPEFOLD-64).

### Changed

- Requires Python 3.11+. Installing with uv failed on 0.16.0 because `apify-client>=3.0`
  needs 3.11 while the package claimed 3.10 (SCRAPEFOLD-64).

### Fixed

- `exa` contents fetch returns the page text as markdown, not the JSON envelope
  (SCRAPEFOLD-64).

## [0.16.0] - 2026-12-04

### Added

- `scrapefold mcp` runs the MCP server over stdio, so
  `uvx --with mcp scrapefold mcp` works without a local install.
- Listed in the official MCP Registry as `io.github.Mihailorama/scrapefold`
  (`server.json`, `mcp-name` marker in README, CI publishes after PyPI).

### Added

- `lurkapi` engine: LurkAPI, a Scrape Creators-compatible social API at
  about half the price ($0.59-0.94 per 1,000 calls). Reuses the Scrape
  Creators routing with `LURKAPI_API_KEY`; TikTok video goes to
  `/v2/tiktok/video`, Reddit posts to `/v1/reddit/post/comments`, Instagram
  profiles take `username`. Joins the twitter, instagram, tiktok, youtube and
  reddit ladders next to `scrapecreators` (SCRAPEFOLD-33).
- `sociavault` engine (`SOCIAVAULT_API_KEY`, `/v1/scrape/<platform>/...`,
  about $2 per 1,000 calls) and `socialfetch` engine (`SOCIALFETCH_API_KEY`,
  resource paths such as `/v1/twitter/profiles/<handle>`, $1.50-2.36 per
  1,000). A Social Fetch answer whose `lookupStatus` is not `found` raises, so
  the ladder escalates. Both race as a fallback step before Bright Data in the
  same five social ladders, because they cost more than the first race
  (SCRAPEFOLD-33).

### Fixed

- `platform_kind` skips any version segment (`/v2/`, `/v3/`), and
  `normalize_social` unwraps `{success, credits_*, data}` gateway envelopes
  (also `credits_used`, `endpoint` and `meta` bookkeeping keys)
  (SCRAPEFOLD-33).
- `normalize_social` reads counters nested under `stats`/`counts`, a TikTok
  profile's `user` object and a Reddit post returned next to its comments, and
  knows the YouTube `*CountInt`, Reddit `selftext`/`ups`/`num_comments` and X
  `retweets` fields. TikTok profiles and videos, tweets, YouTube videos and
  Reddit posts previously came back without handle or counts. Verified live
  against LurkAPI on 2026-11-17 (SCRAPEFOLD-33).
- README, scrapefold.com and `llms.txt` stated 39, 42 or 43 URL engines; the
  registry has 44. All counts now say 44, the landing engine grid lists all 44,
  the landing version reads v0.15.0 and the search count reads Enrichfold's 18.
  A smoke test fails when a stated count drifts from `list_engine_names()`
  (SCRAPEFOLD-34).
- With `lurkapi`, `sociavault` and `socialfetch` the registry has 47 URL
  engines; README, the landing (grid included), `llms.txt` and the social card
  say 47 (SCRAPEFOLD-33).

## [0.15.0] - 2026-11-16

### Added

- `linkedin_public` engine: keyless LinkedIn profile, company and job reader.
  It fetches the public page (crawler User-Agent first, then a browser one)
  and returns its schema.org JSON-LD (`Person` / `Organization` /
  `JobPosting`, plus up to 10 recent posts) in `ScrapeResult.json`. Free, no
  account or cookies; raises `EngineError` on an auth wall or throttling so
  the ladder escalates (SCRAPEFOLD-32).

### Changed

- `linkedin_profile`, `linkedin_company` and `linkedin_job` ladders now start
  with `linkedin_public`, then `keenable` (its page fetch needs
  `KEENABLE_API_KEY` for linkedin.com, about $0.004 per call), then the paid
  vendor steps as before. Live check 2026-11-16 from a datacenter IP: 6 of 6
  URLs through `linkedin_public`; in a burst of 15 profiles LinkedIn throttled
  after 3 and `keenable` served the rest that are public (SCRAPEFOLD-32).

## [0.14.0] - 2026-11-14

### Added

- `scrapingdog_dedicated` engine: Scrapingdog's LinkedIn profile/company
  (`/linkedin`), LinkedIn jobs (`/linkedinjobs`), Amazon product
  (`/amazon/product`) and Twitter (`/twitter`) endpoints, with the request
  parameters ai-utils sends. The JSON payload stays in `ScrapeResult.json`;
  `text`/`markdown` are its rendering. It is the first step of the
  `linkedin_profile`, `linkedin_company`, `linkedin_job`, `amazon_product` and
  `twitter` ladders; the previous steps follow as fallbacks (SCRAPEFOLD-20,
  AIDE-164).
- `scripts/parity_ai_utils.py`: runs the scrapefold engines against a saved
  ai-utils output and prints a field-by-field comparison (needs vendor keys).

### Changed

- ai-utils option parity (SCRAPEFOLD-26): `jina` also reads `JINAAI_API_KEY`;
  `scrapling_stealth` sends `network_idle=True`; `crawl4ai` always forwards
  `wait_ms` as `delay_before_return_html` (5 s by default instead of
  crawl4ai's 0.1 s, so each crawl4ai call now takes about 5 s longer; set
  `wait_ms` lower to shorten it) and fails on `success=False`; `firecrawl`
  sends `only_main_content=True` when `main_content=True` (otherwise
  Firecrawl's default applies). Remaining differences are listed in each
  engine's docstring.
- `scrapingdog_dedicated` fails on a 200 that is empty or error-shaped, so the
  ladder falls back, and skips (no call, no cost, no engine slot) URLs it has
  no endpoint for. LinkedIn ids are percent-decoded.
- Amazon product URLs with a title slug (`amazon.com/<title>/dp/<asin>`)
  classify as `amazon_product`. Short links (`amzn.to`) are not resolved.

### Security

- `api_key=`, `key=`, `token=` and similar query values are masked in httpx's
  request log lines, so keyed engines (`scrapingdog`, `scrapingdog_dedicated`,
  …) no longer write their API key to INFO logs.

## [0.13.0] - 2026-11-14

### Changed

- `crawl_site()` now returns each page's main content: blocks repeated on at
  least half of the crawled pages (nav bar, header, footer, repeated CTAs) are
  dropped from the start and end of every page. On by default through the new
  `ScrapeOptions.strip_boilerplate` (set `False` for full pages). Headings or
  paragraphs that repeat inside the content stay, code fences are never split,
  crawls of fewer than 3 pages are left alone, and a page made only of repeated
  blocks is kept whole. No extra dependency, works with any engine.
  (SCRAPEFOLD-28)

## [0.12.0] - 2026-11-01

### Added

- `lightpanda` engine: drives the Lightpanda binary (Zig/V8, AGPL, spawned as
  a separate process, telemetry off). JS-renders friendly pages in about 1 s
  with no stealth.
- `obscura` engine: starts `obscura serve` (Rust/V8, Apache-2.0, Chrome UA)
  and drives it over CDP with Playwright (`pip install scrapefold[obscura]`).
  It reports the HTTP status, headers and cookies, which the CLI never
  exposes. The page timeout is capped at 25 s; on timeout the partial DOM is
  returned. `extra["obscura_stealth"]` turns on TLS impersonation; it is off
  by default because it got blocked more often in live checks.
- `brightdata_unlocker_sync` engine (alias `brightdata`): Bright Data Web
  Unlocker REST API. Needs `BRIGHTDATA_API_KEY`; the zone comes from
  `BRIGHTDATA_UNLOCKER_ZONE` (default `web_unlocker1`). It keeps the target's
  status code and headers.
- `lightpanda` and `obscura` enforce the crawler's
  `same_host_redirect_scope`.

### Changed

- `static_general`, `ecommerce_other`, `js_spa`: `requests → lightpanda →
  obscura → (scrapling_stealth | cloakbrowser) → paid`. `amazon_product` now
  tries `lightpanda` and `obscura` before the paid engines.
- The default `max_engines` is now 8 (was 4).
- `reddit` / `telegram` ladders: the free JS step is now
  `lightpanda | scrapling_stealth`. `crawl4ai` was there before, but it is an
  optional extra that is often not installed.

### Fixed

- The router never reached the paid tier in `static_general` once the free
  browser extras were installed: four free engines used up the `max_engines=4`
  budget first.
- `obscura` (`ecommerce_other` / `js_spa` and the anti-bot ladders) was listed
  in ladders but never registered, so the router skipped it every time.
- `is_suspicious` accepted the DataDome interstitial, whose marker sits only
  inside `<script>`, and the Amazon "continue shopping" robot check.
- The router now reclassifies a blocked response by vendor signature
  (`reclassify_from_response`) and moves the walk onto `datadome_protected`,
  `perimeterx_protected`, etc. Before, the signatures were never consulted.
  The `requests` and `lightpanda` engines now expose response headers and
  cookies for this check, and the DataDome / PerimeterX signatures also match
  `x-datadome`, `x-px-blocked` and `px-captcha` (SCRAPEFOLD-2).
- `is_suspicious` accepted short JS-app shells (under 500 chars of text, at
  least half of the HTML inline script, e.g. quotes.toscrape.com/js) and
  Jina's "This page maybe requiring CAPTCHA" notice (SCRAPEFOLD-3).
- `brightdata_unlocker_sync`, the last step of most ladders, was not
  registered, so the router always skipped it. The ladder test now checks the
  live engine registry instead of a hand-kept list (SCRAPEFOLD-7).
- Each engine now gets only the remaining walk budget as its `timeout_s`.
  Before, every engine got the full `timeout_s`, so a late step could push
  one `scrape()` far past it (SCRAPEFOLD-18).

## [0.11.0] - 2026-09-26

### Added

- Treg URL extraction via `treg.web.extract`, authenticated with `TREG_TOKEN`.
  Results preserve the upstream provider, Treg call ID, and actual billed cost.
- Treg search through Enrichfold 0.7.0. People search and other catalog sources
  are available through Enrichfold's `TregProvider`.
- A server-enforced spending ceiling for Treg page calls (default $0.01).

## [0.10.0] - 2026-09-25

### Added

- Search adapters for Parallel, You.com, Tavily, Linkup, Seltz, TinyFish, and
  Nimble, and Browserbase in Enrichfold; Scrapefold's search API delegates to
  Enrichfold 0.6.0 while preserving the previous public Python imports.
- URL fetch engines for Linkup, TinyFish, Nimble, and Browserbase.

## [0.9.2] - 2026-09-25

### Fixed

- HTTP errors (status 400 or higher) now trigger engine escalation even when
  their response body is long, so Jina's Mojeek 422 error cannot pass as a
  successful scrape.
- Anti-bot phrases inside JavaScript no longer mark otherwise valid pages as
  blocked, including Google pages containing Closure's `Access denied` string.

## [0.9.1] - 2026-09-25

### Fixed

- DuckDuckGo HTTP 202 challenges and Mojeek HTTP 200 CAPTCHA pages no longer
  pass as successful scrapes; both trigger the engine ladder or a clear failure.
- Bing and Google SERP ladders try free stealth browsers after unavailable or
  unsuccessful specialist engines. Bing now works without paid keys when
  `scrapling_stealth` can fetch the results page.

## [0.9.0] - 2026-09-24

### Added

- Optional 2Captcha assistance in the CloakBrowser engine for AWS WAF
  JavaScript challenges and CAPTCHA pages. Set
  `ScrapeOptions(extra={"2captcha_api_key": key})` or `TWOCAPTCHA_API_KEY`;
  the solver runs only when AWS WAF parameters are present, applies the returned
  token and voucher, reloads the page, and records the reported solve cost.

## [0.8.1] - 2026-09-24

### Fixed

- Jina responses that wrap a target-site error in an HTTP 200 and CloudFront
  block pages without an exposed status code now trigger engine escalation;
  exhausted ladders raise `AllEnginesFailed` instead of returning a block page.

## [0.8.0] - 2026-09-24

### Added

- **Multi-engine web search** (`scrapefold.search`) — a new `search(query)`
  entrypoint parallel to `scrape` / `crawl_site`. Fans out to several SERP
  engines concurrently (`serper`, `exa`, and a keyless `duckduckgo` default)
  and merges their ranked lists with **Reciprocal Rank Fusion**, returning
  deduped `SearchResult`s with an explainable per-engine `score_breakdown` and
  `consensus` count. Engines that error are skipped; the search fails only if
  every engine fails. Own lazy engine registry (`get_search_engine`,
  `list_search_engine_names`); RRF is exposed standalone as
  `reciprocal_rank_fusion` / `fuse`. Pure stdlib + httpx, no ML dependency.

- **Source-span citation pinning** (`scrapefold.citations`) —
  `find_citations(source, data)` pins every leaf of an extracted JSON value
  back to a byte-range `Span` in the source text (exact then
  whitespace/case-normalized match), flagging values absent from the source as
  ungrounded. `cite_result()` grounds `result.json` against its own content;
  `CitationReport` summarizes coverage. `extract_into(..., cite=True)` lands a
  JSON-safe report under `meta["citations"]`. No new dependency.

- **Change detection** (`scrapefold.diff`) — `diff_results` / `diff_text`
  compare two scrapes of one URL on `text` or `markdown` via stdlib `difflib`,
  returning a `ContentDiff` (changed flag, `[0,1]` similarity, added/removed
  lines, unified diff) with whitespace-normalization and a similarity
  threshold. `SnapshotStore` persists the latest result per URL;
  `check_for_changes` scrapes now, diffs against the stored baseline, saves the
  new snapshot, and returns the diff (`None` on first run). Pure stdlib.

### Fixed

- **AWS WAF JavaScript challenges** returning HTTP 202 with “Enable JavaScript
  and then reload” are recognized as blocked pages, so the router tries the
  next scraping engine instead of returning the challenge as a success.

## [0.7.0] - 2026-09-09

### Added

- **Keenable engine** (`keenable`) — pure-httpx adapter for indexed or live
  URL-to-markdown fetch plus web search. Uses `KEENABLE_API_KEY` when present
  and falls back to the rate-limited public endpoints without a key; supports
  fetch/search parameters through `keenable_*` extras. Keyed `fetch` and
  `search` were live-validated against the production API.

- **SpyTrend engine** (`spytrend`) — Facebook/TikTok ad-intelligence over
  SpyTrend's MCP endpoint (it has no REST API). Generic JSON-RPC `tools/call`
  pass-through (`search_ads`, `get_ad`, `search_advertisers`,
  `search_webmasters`, `search_creatives`, `get_trends`, …) driven by
  `opts.extra` (`spytrend_tool` + `spytrend_args`); OAuth `client_credentials`
  (token minted with the required `audience` + `scope=mcp:read`) or a
  pre-obtained Bearer token; JSON and SSE response handling. Live-validated
  end-to-end. Query-based rather than URL→markdown — the target URL is a
  placeholder.

### Fixed

- **SpyTrend token request** now sends the required `audience`
  (`https://mcp.spytrend.com/mcp`) and `scope=mcp:read` — an empty `aud` mints
  a token `/mcp` rejects with `401`. Overridable via `SPYTREND_AUDIENCE` /
  `SPYTREND_SCOPE`.

## [0.6.0] - 2026-08-18

### Added

- **Twingly engine** (`twingly`) — pure-httpx adapter for the Twingly Blog
  Search API v3 (https://app.twingly.com): query-driven blog search over the
  global blogosphere. The scrape target is either a query in Twingly's search
  language (passed through verbatim, e.g. `"ai agents lang:en tspan:3m"`) or
  a blog URL / bare host (routed to a `blog.url:<scheme>://<host>` posts-from-
  this-blog query). `opts.extra["twingly_q"]` overrides the routed query;
  other `twingly_*` extras append as query-language operators
  (`twingly_page_size=30` → `page-size:30`) and `opts.language` maps to
  `lang:`. The XML envelope is parsed into `ScrapeResult.json`
  (match counts + `posts` list) and rendered as an LLM-ready markdown digest
  into `markdown`/`text`. Auth via the `apiKey` query parameter with the key
  read from `TWINGLY_SEARCH_KEY`; in-band `<error code>` responses raise
  `EngineError` so the router can escalate.

- **EnrichLayer engine** (`enrichlayer`) — pure-httpx adapter for the
  EnrichLayer REST API (https://enrichlayer.com, the Proxycurl successor):
  LinkedIn person (`/in/`), company (`/company/`, `/showcase/`), school
  (`/school/`) and job (`/jobs/view/`) URLs are routed to the matching
  `/api/v2/*` endpoint and returned as structured `ScrapeResult.json`; person
  profiles can also be resolved from Twitter/X and Facebook profile URLs.
  Auth via `Authorization: Bearer` with the key read from
  `ENRICHLAYER_API_KEY`. `opts.extra["enrichlayer_endpoint"]` forces any
  other endpoint (person lookup, reverse email, …) and other
  `enrichlayer_*` extras pass through as query params (`use_cache`,
  `live_fetch`, `extra`, …). Joins the `linkedin_profile`,
  `linkedin_company` and `linkedin_job` ladder races ahead of
  `apify_linkedin`. Person/company/school payloads normalize into
  `ScrapeResult.social` (new `public_identifier` / `follower_count` aliases
  in `scrapefold.social`).

- **Tag release workflow** (`.github/workflows/tag-release.yml`) — creates an
  annotated release tag via `workflow_dispatch` after verifying it matches
  `__version__`; for environments that cannot push tags directly. Documented
  in the CONTRIBUTING release checklist (which now also reflects that the
  version lives in `src/scrapefold/__init__.py`, not `pyproject.toml`).

### Changed

- **Landing page UX** (docs-only, scrapefold.com):
  - "One-click install for AI agents" is the first section after the hero.
  - Hero CTA hierarchy reordered for onboarding: primary "Copy setup prompt
    for my agent" button + `fetch scrapefold.com/install.md` line, then the
    `pip install` chip; Star-on-GitHub / PyPI demoted to small links.
  - Sticky top nav with anchor links, skip link, `:focus-visible` outlines,
    `aria-live` copy feedback, keyboard-operable copy chips, higher-contrast
    dim text, `prefers-reduced-motion` support, hover micro-interactions.
  - Social card served as PNG (`assets/social-card.png`) — SVG `og:image` is
    not rendered by most platforms.

## [0.5.0] - 2026-07-23

### Added

- **MCP server implemented** (`scrapefold-mcp`) — the console-script scaffold
  is now a real stdio server built on the official `mcp` SDK (FastMCP), with
  four tools: `scrape_url` (single URL → `ScrapeResult` JSON, with
  `engines`/`render_js`/`stealth` args), `crawl_site` (whole site → stitched
  markdown), `list_engines`, and `classify_url`. Payloads stay LLM-friendly:
  `screenshot_b64` is dropped and oversized `html` is nulled. Without the
  `mcp` extra the entry point exits 2 with an install hint.
- **One-click MCP registration** — new `scrapefold install <client>` CLI
  command (`claude` / `codex` / `cursor` / `vscode` / `generic`): invokes the
  client's own registration CLI when on PATH (`claude mcp add …`,
  `codex mcp add …`, `code --add-mcp …`), merges `~/.cursor/mcp.json` in
  place for Cursor, or prints the standard `mcpServers` JSON. `--print-only`
  previews, `--json` emits the config alone. Logic lives in
  `scrapefold/install.py` (pure, unit-tested planning + JSON merge).
- **`scrapefold update`** — self-update command: `--check` compares the
  installed version against the latest PyPI release (`--json` for agents),
  the default action upgrades via the running interpreter's pip, with
  `--extras "mcp,firecrawl"` to keep extras in the requirement.
- **Structured MCP failures + token budget** — `scrape_url` returns
  `{"url", "error": "all engines failed", "failures": [...]}` instead of a
  raw exception when the ladder is exhausted; a budget test pins all four
  tool definitions + instructions at ≈750 estimated tokens so they stay
  agent-cheap.
- **Wayback engine** (`wayback`) — free, keyless dead-link recovery via the
  Internet Archive: availability-API lookup → raw (`id_`) snapshot fetch →
  markdown, with the result honestly marked in the `json` slot
  (`{"source": "archive.org", "snapshot_timestamp", "snapshot_url"}`) and
  `meta["archived"] = True`. Pin a date with `extra["wayback_timestamp"]`.
  Raises a clean `EngineError` when no snapshot exists — never fake content.
- **Focused extraction** (`--focus` / MCP `scrape_url(focus=...)`) — BM25
  block filtering of the final markdown (stdlib-only): keeps only blocks
  relevant to the query plus their governing headings, in page order, with
  `[...]` omission markers and a relative-score threshold; falls back to the
  full page when nothing matches. Saves most of the context tokens when an
  agent needs one fact from a long page.
- **`scrapefold doctor`** — post-install health check: version, Python,
  MCP-extra presence, and per-engine importability (`--json` for agents).
  Referenced as the verify step in the agent setup prompt.
- **Agent setup prompt page** — `docs/install.md`, served raw at
  `https://scrapefold.com/install.md` (new `docs/.nojekyll`), gives any AI
  agent a complete fetchable install instruction; `docs/llms.txt` indexes it.
  The landing page gained a here.now-style "Copy setup prompt for my agent"
  button (with a visible `fetch https://scrapefold.com/install.md` fallback
  line), an "One-click install for AI agents" section with an Add-to-Cursor
  deeplink, and a copyable MCP config JSON.

- **pydoll engine** (`pydoll`) — free, local, stealth-first Chromium driven
  directly over the Chrome DevTools Protocol with **no WebDriver** and no
  `navigator.webdriver` flag, built to clear Cloudflare / Turnstile challenges
  without plugins. Maps `user_agent`, `language`, `cookies` (injected before
  navigation), `wait_ms`, `wait_for_selector`, `take_screenshot`, `timeout_s`;
  extra raw Chrome flags via `extra["pydoll_args"]` and an explicit browser
  path via `extra["pydoll_binary"]` (for containers where auto-detection
  fails). Duplicate / pydoll-reserved flags (e.g. `--no-first-run`) are
  de-duplicated and never crash the scrape. Lazy-imported SDK
  (`pip install scrapefold[pydoll]`), `cost_usd=0.0`. Raced into the free
  stealth tier of the general, `js_spa`, `ecommerce_other`, and
  `cloudflare_protected` ladders.
- **Camoufox engine** (`camoufox`) — free, local anti-detect **Firefox** whose
  fingerprint is coherent at the browser source level, passing anti-bot walls
  that patched-Chromium engines leak on. scrapefold's only Firefox-based
  stealth path, giving the ladder fingerprint diversity a second Chromium can't.
  A drop-in Playwright browser: maps `language`→`locale` + `Accept-Language`,
  `custom_headers`, `cookies`, `wait_until`, `wait_ms`, `wait_for_selector`,
  `take_screenshot`, `timeout_s`; `camoufox_*` launch-option passthrough via
  `extra` (proxy, os, geoip, fingerprint). `user_agent` is intentionally
  dropped to keep the fingerprint coherent. Lazy-imported SDK
  (`pip install scrapefold[camoufox]` + `python -m camoufox fetch`),
  `cost_usd=0.0`. Raced alongside pydoll in the free stealth tier.
- **Main-content extraction** — `ScrapeOptions(main_content=True)` re-derives
  `ScrapeResult.text`/`.markdown` from the main article body (nav / ads /
  boilerplate stripped) via [Trafilatura](https://github.com/adbar/trafilatura),
  applied **centrally** in `ScrapeEngine.scrape` so every HTML-producing engine
  in a fallback chain honors it. Degrades gracefully: if `trafilatura` is not
  installed or finds no article, the engine's full-page output is kept
  unchanged (never blanks a result). New helper
  `scrapefold.html_to_text.html_to_main_content`; optional extra
  `pip install scrapefold[trafilatura]`.
- **Proxy rotation layer — "proxy over proxy"** (`scrapefold.proxy`). A
  health-scored `SessionPool` that sits *above* each engine's single-proxy
  setting: pass `ScrapeOptions(proxies=(...))` (or a crawl-spanning
  `extra["proxy_pool"]`) and, when a response looks blocked, the router retries
  the **same** engine behind a **different exit IP** before escalating to the
  next (more expensive) tier — the cheaper win for datacenter / residential
  fleets. Sessions accrue strikes on blocks (Crawlee-style), retire past a
  threshold (`max_errors`, default 3), and heal one strike on a clean response;
  rotation is capped per engine by `extra["proxy_max_rotations"]` (default 2).
  New unified `ScrapeOptions.proxy` maps to each proxy-capable engine's native
  option (Camoufox `proxy` dict, pydoll `--proxy-server`, scrapling `proxy`);
  vendor engines that manage their own fleet drop it. The engine abstraction is
  untouched — engines still take one proxy, the pool owns which. Fully opt-in:
  with no proxies configured, the router path is unchanged. Resolves
  TECH_DEBT #14.
- **AutoThrottle — adaptive crawl politeness** (`scrapefold.crawler.throttle`).
  A [Scrapy](https://github.com/scrapy/scrapy)-style per-host controller: set
  `ScrapeOptions(autothrottle=True)` and `crawl()` sleeps an adaptive delay
  before each page fetch, easing toward `latency / target_concurrency` from an
  EWMA of observed latency, **never speeding up** on a non-2xx response, and
  backing off hard (2×) on `429` / `503` or a hard fetch failure — clamped to
  `[min_delay, max_delay]`. Keeps a large crawl from hammering a slow or
  rate-limiting origin (and inviting the blocks the stealth engines were added
  to dodge). Tuning via `extra["autothrottle_target_concurrency" | "start_delay"
  | "max_delay" | "min_delay"]`. Pure crawler-layer, opt-in (default off →
  zero sleeps); engines, `ScrapeResult`, and single-URL `scrape()` untouched.
  Resolves TECH_DEBT #15.
- **LLM-schema extraction** (`scrapefold.extract`) — ScrapeGraphAI-shaped
  "describe what you want, the LLM extracts it", built strictly on a
  **user-provided** async callable (`async def my_llm(prompt: str) -> str`);
  no vendor LLM SDK, no new dependency (golden rule #5).
  `extract(source, schema=…, llm=…)` prompts with the result's markdown (or a
  raw string) + the schema — a JSON-Schema-style mapping or a plain
  natural-language field description — and returns the parsed JSON;
  `extract_into(result, …)` lands it in a frozen copy's `ScrapeResult.json`
  (+ `meta["llm_extracted"]=True`) — the same slot native structured engines
  (Firecrawl `/extract`, AnySite, Apify) fill, generalized to any engine's
  output. Lenient reply parsing (code fences / surrounding prose), a cheap
  dependency-free structural check (top-level `type`, `required` keys), a
  self-correcting retry loop that feeds the rejection reason back to the LLM
  (`max_retries`, default 1), content capped at `max_content_chars` (default
  150k chars), and `ExtractionError` carrying the last raw reply. Resolves
  TECH_DEBT #16.
- **Sync wrappers** — `scrape_sync(url, opts=None)` and
  `crawl_site_sync(url, opts=None, output=None, **kwargs)` for sync codebases.
  Each call runs the async API on a fresh event loop in a dedicated worker
  thread, so they keep working even when the calling thread has a running or
  *leaked* event loop (the Playwright-Sync-API failure mode where a bare
  `asyncio.run(scrape(...))` raises `RuntimeError`). `scrape_sync`
  deliberately takes no `pool` — engine-pool clients are bound to the loop
  they were created on; use `crawl_site_sync` (one loop spans the whole
  crawl) or the async API for connection reuse. Resolves TECH_DEBT #12.
- **Router budget & billing correctness** (P1 cluster, TECH_DEBT #1–#5):
  - `budget_mode` is now wired: a ladder step declaring
    `reset_user_fast_track` gets fresh `cost_usd`/`engines_tried` headroom
    (clock and reclassification guard kept); `reset_fresh_session`
    additionally resets `elapsed_ms`/`reclassifications`. No ladder sets a
    non-`inherit` mode yet, so default walks are unchanged (#1).
  - Race billing documented + pinned by tests: under the sequential race
    walk every invoked engine credits its cost to the walk budget — `sum_all`
    semantics matching real vendor spend (a blocked 200 was still billed);
    `winner_only`/`max` become distinct only with future concurrent fan-out
    (#2).
  - New `EngineCapabilities.bills_failed_attempts`, set on all 17
    per-call-billed paid engines, and
    `ladders.derive_budget_accounting(engines)` deriving a race's billing
    mode from those flags; a golden test asserts every `RaceStep` in
    `LADDERS` declares exactly the derived mode — billing modes are now
    data-checked, not trusted (#4).
  - Per-engine `avg_response_mb_estimate` set across the registry: browser
    session engines 15 MB, rendered-HTML proxy APIs 3 MB, markdown/JSON API
    engines 0.5 MB — feeding the router's per-engine cost gate, which reads
    each engine's own estimate (#3, #5).

### Changed

- Engine count 27 → 29 (pydoll, camoufox). README engine tables and
  `_VALID_ENGINES` ladder guard updated.
- The free stealth engines (`camoufox`, `pydoll`, `scrapling_stealth`) now read
  the unified `ScrapeOptions.proxy`, so a rotation pool can thread an exit IP
  into each.

## [0.4.0] - 2026-07-09

### Added

- **Serper engine** (`serper`) — page scrape via `https://scrape.serper.dev`, returning native text + markdown and any JSON-LD structured data. Pure httpx, no SDK. Reads `SERPER_API_KEY`.
- `maxun` engine — REST adapter for a self-hosted
  [Maxun](https://github.com/getmaxun/maxun) instance (open-source no-code
  web data extraction platform). Runs a recorded robot via the **verified**
  synchronous API contract (`x-api-key` auth,
  `POST /api/robots/{id}/runs`): the robot's captured list/field/crawl/search
  output lands in `ScrapeResult.json`, page markdown/HTML fill the text
  slots, screenshots and LLM summary/promptResult go to `meta`. The robot is
  selected via `extra["maxun_robot_id"]` (no URL→robot default);
  `extra["maxun_duplicate_for_url"]=True` opts into Maxun's documented
  robot-duplication flow to retarget the recorded robot at the scraped URL.
  Instance location via `MAXUN_BASE_URL` (default `http://localhost:8080`),
  key via `MAXUN_API_KEY`. Self-hosted → `cost_usd=0.0`.

### Changed

- Refreshed current docs/backlog status after the 0.3.0 social-engine release.

## [0.3.0] - 2026-06-28

### Added

- `telegram` engine + `telegram` / `vk` / `max` site classes. Telegram is a
  first-class **global** social platform (not lumped under `russian_social`):
  the free `telegram` engine fetches public-channel HTML previews
  (`t.me/s/<channel>`, single-message embeds) and parses them into normalized
  `Post` objects — text, media (photo/video + thumbnail), view count,
  timestamp, author — with no API key. `vk` (vk.com / vk.ru) and `max` (max.ru)
  get dedicated classes and stealth-led ladders; their structured path is the
  `apify_actor` engine — best-effort default Telegram/VK/Max actors added
  (flagged for verification) and wired into the vk/max ladders, plus
  host→platform labelling so `.social` is tagged correctly.
- Telegram-analytics engines `tgstat`, `telemetr`, `labelup` — structured REST
  adapters that normalize into `ScrapeResult.social` (`platform="telegram"`).
  `tgstat` follows TGStat's **verified** API contract (channel/posts/post
  routing, `token` query auth, `{"status":"ok","response":…}` envelope).
  `telemetr` follows Telemetr.io's **verified** API contract
  (https://api.telemetr.io/api-docs/openapi.json): `x-api-key` auth, and a
  two-step resolve — `/channels/search` maps a public `t.me` slug to Telemetr's
  numeric `internal_id`, then `/channel/info` (profile), `/messages/channel`
  (feed), or `/messages/by_id` (single post). `telemetr_internal_id` skips the
  search step; `telemetr_endpoint` forces a raw single-call path.
  `labelup` follows LabelUp's **verified** API contract
  (https://help.labelup.ru/article/23384): `GET /api/v2/accounts/statistics`
  with `Authorization: Bearer` + `X-Requested-With: XMLHttpRequest`. It is
  genuinely **multi-platform** (Instagram, YouTube, VK, Telegram, TikTok,
  RUTUBE, Dzen) — `scrape(url)` routes via the universal `?url=` param, with
  `network_id`/`nickname`/`uid`/`id` lookups and a `labelup_endpoint`
  raw-gateway escape hatch; the normalized `platform` is inferred from the URL
  host (or `extra["labelup_platform"]`), never hard-coded. `tgstat` /
  `telemetr` are raced into the `telegram` ladder behind the free engine.
- `platform_for_url()` helper in `scrapefold.social` — shared host→platform map
  (incl. Telegram/VK/Max/OK/Dzen/RuTube/Twitch/Threads/…) used by `apify_actor`
  and `labelup` to tag `.social` when the platform is known only from the URL.
- Normalized social entities (`scrapefold.social`) — a thin, best-effort layer
  that maps the many vendor JSON envelopes onto a stable
  `Profile` / `Post` / `Comment` shape (with a light `Author`), so callers read
  `post.like_count` without caring whether the vendor spelled it `likeCount`,
  `diggCount`, or `favorite_count`. `normalize_social(payload, platform=…,
  kind=…)` is hint-driven (engines derive `platform`/`kind` from the endpoint
  via `platform_kind`) and infers the kind from the field signature when no
  hint is given. `Post` carries a `media` list of `Media` (image/video URL +
  optional thumbnail), extracted best-effort from single-media posts, carousels
  / galleries (`media`, `images`, `childPosts`, …), nested media objects, and
  bare URL lists — de-duplicated, with the post permalink never mistaken for an
  image. The untouched vendor payload is always kept on each entity's
  `.raw`. `ScrapeResult` gains an additive `social` slot, populated by every
  social-structured engine — `scrapecreators`, `socialcrawl`, `apify_actor`,
  and `apify_linkedin` (LinkedIn profiles, with `firstName`/`lastName` composed
  into a single `name`). HTML/markdown engines (`anysite`, `firecrawl`, …) and
  the non-social-structured services (`exa` neural search, `outscraper`
  business insights) leave `social=None`. The types and `normalize_social` are
  re-exported from the package root.
- `apify_actor` engine — universal [Apify](https://apify.com) Actor adapter that
  generalises the LinkedIn-only `apify_linkedin` engine to any actor. Public
  social URLs (Instagram, TikTok, X/Twitter, YouTube, Facebook, Reddit,
  LinkedIn) route to a sensible default actor, while
  `extra["apify_actor_id"]` reaches any actor in Apify's catalogue and
  `apify_*` extras pass through into the actor `run_input`. Multi-item runs
  (post feeds, comment threads) return the full list in `ScrapeResult.json`;
  single-item runs return the object. Keyed by `APIFY_API_TOKEN`, lazy-imports
  the existing `scrapefold[apify]` SDK, and is registered under the `apify`
  alias. Wired into the Twitter/Instagram/TikTok/Facebook/YouTube/Reddit
  ladders.
- `tiktok` site class — TikTok URLs were previously unclassified and fell back
  to the general (plain-HTTP-first) ladder. They now classify to a dedicated
  `tiktok` class whose ladder leads with a paid social-gateway race
  (`scrapecreators`, `socialcrawl`, `apify_actor`) and falls back to a stealth
  unlocker, never plain `requests`.
- `pixelrag` engine — local [PixelRAG](https://github.com/StarTrail-org/PixelRAG)
  `pixelshot` adapter for URL-to-screenshot-tile capture plus an injected
  VLM/OCR tile reader hook (`extra["pixelrag_reader"]`) that turns the tiles
  into `ScrapeResult.text`, `ScrapeResult.markdown`, and structured per-tile
  JSON under `ScrapeResult.json["reader"]`. Without a reader, the engine still
  returns the capture manifest and file URIs. With `take_screenshot=True`, it
  also exposes the first tile in `ScrapeResult.screenshot_b64`. The optional
  `scrapefold[pixelrag]` extra is guarded for Python 3.12+ because PixelRAG's
  upstream package currently requires Python 3.12; Python 3.10/3.11 callers can
  set `PIXELRAG_BIN` to a `pixelshot` executable from another environment.
- `socialcrawl` engine — [SocialCrawl](https://www.socialcrawl.dev/) REST API
  gateway for public social data. Pure-`httpx`, JSON-native, and keyed by
  `SOCIALCRAWL_API_KEY`; normal URL scrapes map TikTok, Instagram, YouTube,
  Facebook, X/Twitter, LinkedIn, and Reddit URLs to matching SocialCrawl
  endpoints, while `extra["socialcrawl_endpoint"]` exposes arbitrary GET
  endpoints with prefixed query-param forwarding. Wired into the paid social
  and LinkedIn ladders.

### Changed

- Refreshed roadmap / technical-debt docs after the `0.2.0` release so
  router fan-out, MCP server implementation, sync wrappers, and remaining
  residential-proxy fallback work are tracked as future follow-ups.

## [0.2.0] - 2026-06-19

### Docs / Project

- **Project website** — published at **[scrapefold.com](https://scrapefold.com)**
  (GitHub Pages from `/docs`, custom domain with enforced HTTPS / Let's
  Encrypt). A single self-contained `docs/index.html` landing page (no build
  step): hero, value-prop cards, 15-engine grid, how-to-choose, quickstart,
  and an ecosystem footer.
- **README presentation layer** — hero block (logo + terminal-demo SVG),
  centered badges incl. a GitHub-stars badge, an at-a-glance stats row, a
  30-second taste snippet, and two star CTAs. The ASCII architecture diagram
  is replaced by `docs/assets/architecture.svg` (ASCII kept as a collapsible
  fallback). All existing technical tables are unchanged. (PR #2)
- **Brand assets** — hand-authored, self-contained SVGs under `docs/assets/`:
  `logo.svg` (dark-text, for light backgrounds), `logo-dark.svg` (white
  wordmark, for the dark landing hero), `demo.svg`, `architecture.svg`,
  `social-card.svg` (1200×630 OG card), and `favicon.svg`.
- **Ecosystem cross-links** — README "Built by" + landing footer now link
  Docfold, Datatera.ai, Orquesta AI, AI Agent Labs, and an author Connect
  line (LinkedIn / X / GitHub).
- `pyproject` `Homepage` → `https://scrapefold.com/`; repo topics set
  (`web-scraping`, `markdown`, `llm`, `anti-bot`, `crawler`, `playwright`,
  `mcp`, `python`, `firecrawl`, `stealth`).

### Added

- `exa` engine — Exa REST API integration for Search, Contents, Find Similar,
  Answer, and Agent runs. Pure-`httpx`, no SDK dependency; key from
  `EXA_API_KEY`. LinkedIn profile/company URLs default to Exa public
  `people` / `company` search modes and the engine is wired into the
  `linkedin_profile` and `linkedin_company` ladders.
- `scraperapi` engine — ScraperAPI REST adapter with JS render, country
  routing, premium proxies, forwarded headers/cookies, native markdown output,
  AI Parser JSON output, target status propagation, and dynamic credit-cost
  reporting from ScraperAPI response headers. Pure-`httpx`, no SDK dependency;
  key from `SCRAPERAPI_API_KEY`.
- `scrapecreators` engine — [Scrape Creators API](https://scrapecreators.com/)
  (`api.scrapecreators.com`) for public social-media data. Site-classified and
  JSON-native: maps the target URL to the matching `/v1/<platform>/<resource>`
  endpoint (TikTok, Instagram, YouTube, Twitter/X, Reddit) and returns the
  payload in `ScrapeResult.json` with post-converted text/markdown. `x-api-key`
  auth, pure-`httpx`, no extra dependency; key from `SCRAPECREATORS_API_KEY`.
  Force an endpoint via `extra["scrapecreators_endpoint"]`. Wired in as the
  lead option for the `twitter` / `instagram` / `reddit` ladders.
- `oxylabs` engine — Oxylabs Web Scraper API via the realtime (synchronous)
  endpoint `https://realtime.oxylabs.io/v1/queries`, using the `universal`
  source. Supports JS rendering (`render="html"`), screenshots
  (`render="png"`), geo routing (`country` → `geo_location`), and forwarded
  headers / cookies via the universal `context`. Credentials from
  `OXYLABS_USERNAME` / `OXYLABS_PASSWORD`; pure-`httpx`, no extra dependency.

## [0.1.1] - 2026-05-26

Patch release: bug fix for `crawl_site()` on anti-bot-protected sites.

### Fixed

- `crawl_site()` URL discovery (sitemap.xml / robots.txt / BFS link
  extraction) now escalates through the full engine ladder instead of
  using a hardcoded `httpx.AsyncClient`. Previously, on a
  Cloudflare-protected site the per-URL ladder worked but the upstream
  sitemap fetch returned the same 403 block page that the cheap
  `requests` engine would get → discovery collapsed to `{root}` and
  `crawl_site()` produced 1 page instead of N. (TECH_DEBT #10)

### Added

- `scrapefold.crawler.sitemap.FetchedDoc` and `DiscoveryFetcher` — public
  extension point for `discover_urls(..., fetcher=...)` so callers can
  inject custom fetch logic (e.g., to route through their own retry/proxy
  stack). When `fetcher=None`, the legacy httpx-based path is preserved
  for backward compatibility with existing direct callers.

### Filed (not yet implemented)

- `TECH_DEBT.md` #12 — `scrape_sync` / `crawl_site_sync` wrappers robust
  to leaked event loops in the caller's main thread (common with
  Playwright Sync API). Sync callers can work around with a 5-line
  `ThreadPoolExecutor` shim today; promoting that pattern into a public
  helper is queued for v0.2.

## [0.1.0] - 2026-05-26

First stable release. Promotes `0.1.0rc1` to stable with no code changes —
the RC bundle (simplify pass, detection fix, LLM-QA harness, generic
migration guide) is now the v0.1.0 surface.

### Added

- `docs/migration-guide.md` — generic four-pass migration guide for
  consumers replacing a hand-rolled fetcher cascade with scrapefold.
  Frontmatter + Problem / Proposed Solution / Affected Files / Test Plan
  / Edge Cases / Out of Scope structure.

### Frozen surface

- Public API: `from scrapefold import scrape, crawl_site, ScrapeOptions, ScrapeResult, CrawlResult, ScrapeEngine, EngineCapabilities, EngineError, RedirectScopeViolation, AllEnginesFailed`.
- CLI: `scrapefold scrape | crawl | list-engines | classify`, all with `--json` and `--per-page-dir` where applicable.
- MCP server: `scrapefold-mcp` entry point.
- Disk cache: sha256-keyed, mtime-TTL via `cache_ttl_days`, sharded directory layout.
- 19 engines registered (subset available by default; lazy import via extras).

### Tested

- 631 unit + integration tests passing offline.
- Live smoke on six real-world targets covering static HTML, SPA, Cloudflare-protected, and IP-geofenced architectures. 5/6 reachable; all reachable verified REAL (LLM QA score 7–9 / 10).

### Known limitations (tracked in `docs/TECH_DEBT.md`)

- Sitemap / robots / BFS discovery does not escalate engines (ticket #10, deferred to v0.2).
- No residential-proxy engine for IP-geofenced targets (ticket #11, deferred to v0.2).

## [0.1.0rc1] - 2026-05-25

First release candidate for v0.1.0. API surface is frozen pending downstream
consumer validation. No new functionality vs. 0.1.0a4 — this RC bundles the
simplify pass, the live-smoke detection fix, and the QA harness.

### Added

- `scripts/live_smoke.py --llm-qa` — opt-in flag that asks Claude
  (`claude-sonnet-4-6`, per the explicit-model audit rule) to classify each
  scraped page as REAL / BLOCK / THIN with a 0–10 confidence score. Verdicts
  surface in the markdown report. Scraped content is treated as untrusted
  data in the prompt.
- `docs/TECH_DEBT.md` ticket #10 — sitemap / robots / BFS discovery does not
  escalate engines (P2, deferred to v0.2). Surfaced by live smoke: a
  Cloudflare-protected homepage succeeds via `scrapling_stealth`, but the
  sitemap.xml fetch uses hard-coded httpx and returns a block page, so the
  crawl collapses to `{root}` and produces 1 page instead of N.
- `docs/TECH_DEBT.md` ticket #11 — no residential-proxy engine for
  IP-geofenced targets (P2, deferred to v0.2). A subset of targets are
  unreachable from US/EU IPs at the TCP layer; stealth doesn't help.
  Reinstate `brightdata_unlocker` as a real engine for geofenced site
  classes.

### Changed

- `scrapefold.detection.is_suspicious` — 403 / 429 / 503 status codes now
  flag suspicious regardless of body length. A live target was found
  returning a ~500-byte localised block page on 403 that was previously
  accepted as success because text > 200 chars; the router now correctly
  escalates to `scrapling_stealth` and serves real content (independently
  verified at 9/10 by the LLM QA pass). 404 / 401 / 410 remain non-suspicious
  (legitimate protocol responses).
- Simplify pass on Pack 5 + 6 — no functional change. Folded
  `path.exists`/`stat`/`read_text` into a single `_stat_and_read_sync` so
  `Cache.get_text` issues one `asyncio.to_thread` call instead of three.
  `EnginePool.aclose` now closes engines in parallel via `asyncio.gather`.
  `CrawlResult.failures` default switched from `field(default_factory=tuple)`
  to `= ()` (immutable, no factory needed).

### Validated

- Live smoke against six real-world targets covering static HTML, SPA,
  Cloudflare-protected, and IP-geofenced architectures. 5/6 reachable;
  all reachable targets verified REAL by an independent LLM. Cloudflare-
  protected targets escalate to `scrapling_stealth` and produce real
  homepage content (REAL 8–9/10).

## [0.1.0a4] - 2026-05-25

Pack 6 — Minimal Typer CLI with four subcommands (`scrape`, `crawl`, `list-engines`, `classify`), `--json` everywhere, and `--per-page-dir` for per-URL markdown output.

### Added — Pack 6 Typer CLI

- `src/scrapefold/cli.py` — full Typer CLI replacing the S1 stub. Four subcommands:
  - `scrape <url>` — single-URL scrape; `--json` emits `ScrapeResult` as JSON; `--output PATH` writes markdown to disk; `--engines <comma-list>` overrides engine selection.
  - `crawl <url>` — site crawl via `crawl_site()`; `--output PATH` writes stitched markdown; `--per-page-dir DIR` writes `<sha256(url)[:16]>.md` per crawled page with one `wrote <path> (<url>)` line to stderr per file; `--max-pages N` sets page limit; `--json` emits `{"output": path}` summary.
  - `list-engines` — prints sorted engine names; `--json` emits a JSON list.
  - `classify <url>` — prints the `SiteClass` the router assigns; `--json` emits `{"url": ..., "site_class": ...}`.
  - `--version` (root flag) — prints `__version__` and exits.
  - All errors fatal: `AllEnginesFailed` → exit 1; invalid options → exit 2 (Typer default).
- `tests/test_cli.py` — 16 tests via `typer.testing.CliRunner` covering all four subcommands, `--json` variants, `--output`, `--engines`, `AllEnginesFailed` exit code, `--version`, `--help` subcommand listing, and four `--per-page-dir` tests (file count, sha256 filename, stderr output, stitched + per-page coexistence).

### Added — `--per-page-dir` (per-URL markdown output)

The `crawl` subcommand's `--per-page-dir DIR` flag writes each `CrawlResult.pages[*].markdown` to `DIR/<sha256(url)[:16]>.md` and prints `wrote <path> (<url>)` to stderr. This is the load-bearing output path for downstream consumers that ingest one markdown file per URL.

### Changed — `__version__` bumped to `0.1.0a4`

## [0.1.0a3] - 2026-05-25

Pack 5 rescue — disk cache, EnginePool, and CrawlResult return type. All Pack 4 SSRF protections preserved. New modules are additive; existing engine/router/crawler SSRF contract is intact.

### Added — disk-backed TTL cache (`scrapefold.cache`)

- `src/scrapefold/cache.py` — SHA-256-keyed disk cache for `ScrapeResult`, TTL via file mtime, atomic writes, sharded directory layout, strict opts canonicalization. `Cache.get()` and `Cache.set()` accept `opts: ScrapeOptions` to honour `opts.skip_cache=True`. Disk I/O is non-blocking via `asyncio.to_thread`.
- `crawl_site()` / `crawl()` consult the cache when `opts.extra["cache_dir"]` is set; `opts.skip_cache=True` bypasses both read and write.

### Added — engine instance pool (`scrapefold.pool`)

- `src/scrapefold/pool.py` — `EnginePool` caches engine instances across the lifetime of a crawl, avoiding repeated TLS handshakes and SDK init costs. Idempotent `aclose()`, raises `RuntimeError` when accessed after close.
- `router.walk()` accepts an optional `pool: EnginePool | None` parameter. When `None` (default), an ephemeral pool is created and closed in a `finally` block. Caller-owned pools are never closed by the router.
- `crawl()` creates one `EnginePool` spanning all per-URL scrape calls and closes it in `finally`.

### Added — `CrawlResult` return type (`scrapefold.crawler.result`)

- `src/scrapefold/crawler/result.py` — `CrawlResult(pages, stitched_path, failures)` frozen dataclass. `crawl_site()` now returns `CrawlResult` instead of `Path`.
- `pages: tuple[ScrapeResult, ...]` — successfully scraped pages in discovery order.
- `stitched_path: Path | None` — where the stitched markdown was written.
- `failures: tuple[str, ...]` — per-URL failure strings formatted `"<url>:<ExcClass>:<msg>"`.
- `CrawlResult` and `EnginePool` re-exported from `scrapefold` top-level.

## [0.1.0a2] - 2026-05-24

Pack 3 — sequential router shell + Cloudflare Browser Rendering engine + comprehensive cost/policy/timeout enforcement. The public `scrape()` path is live for sequential ladders and explicit `opts.engines` overrides; the router now walks `RaceStep` members sequentially (parallel fan-out remains deferred to v0.2). `AllEnginesFailed` is now a structured exception with `.url` and `.failures` attributes. Release mechanics scaffolded: dynamic version from `__init__.py`, dep-freshness audit script, CHANGELOG gate.

### Changed — dependency floors refreshed

- Bumped lower-bound pins to current PyPI stable (pack-opening
  freshness policy from spec §4.4). Affected pins:
  - `tldextract` 5.0 → 5.3
  - `beautifulsoup4` 4.12 → 4.14
  - `typer` 0.12 → 0.25
  - `firecrawl-py` 4.0 → 4.27
  - `selenium` 4.25 → 4.44
  - `apify-client` 2.2 → 3.0
  - `mcp` 1.0 → 1.27
  - `pytest` 7.0 → 9.0
  - `pytest-asyncio` 0.21 → 1.3
  - `pytest-httpx` 0.30 → 0.36
  - `ruff` 0.4 → 0.15
  - `mypy` 1.8 → 2.1

### Changed — structured AllEnginesFailed (consumer error contract)

- `AllEnginesFailed` now carries `.url: str` and `.failures: list[str]`.
  Consumers no longer need to parse the exception message. The
  `failures` list shape is `"<engine>:<reason>:<detail>"` (e.g.
  `"firecrawl:error:404 Not Found"`, `"jina:empty"`,
  `"scrapingbee:unavailable"`, `"budget:cost"`). Downstream consumer
  migrations target this contract directly.

### Fixed — golden-rule violation: router now consults detection.is_suspicious

- The sequential router shell originally only checked `result.is_empty()`
  for advancement — a captcha page with non-empty text would have been
  returned as success. Per `docs/conventions/golden-rules.md` ("Suspicious-
  content detection lives in one place"), the router now calls
  `scrapefold.detection.is_suspicious(result)` after the empty check and
  advances on True with a `"<engine>:suspicious"` failure entry.
- Internal: `_resolve_policy` site_class arg typed as `SiteClass` instead
  of `str`; load-bearing `type: ignore[arg-type]` removed.

### Fixed — detection: is_suspicious short-text check is now conjoint

- `detection.is_suspicious` previously flagged any result with fewer than
  50 chars regardless of HTTP status. Now short-text is only suspicious
  when the status code is also non-2xx or when the result is empty,
  eliminating false positives for legitimately short pages (e.g. API
  endpoints returning `{"ok":true}`).

### Added — Pack 3 cloudflare engine

- `src/scrapefold/engines/cloudflare.py` — wraps Cloudflare Browser
  Rendering into scrapefold's `ScrapeEngine` ABC. Calls `/markdown` first
  (native markdown), falls back to `/content` (raw HTML → html_to_text).
  Env: `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID`.
- `tests/test_engine_cloudflare.py` — 13 tests covering both endpoints,
  fallback paths, auth headers, body shape, is_available gating,
  registry registration.
- `docs/workflows/development.md` — env-var table fixed
  (`CLOUDFLARE_API_KEY` → `CLOUDFLARE_API_TOKEN`, matching Cloudflare's
  Bearer-token convention).

### Added — Pack 3 router shell (sequential)

- `src/scrapefold/router.py` — `async walk(url, opts) -> ScrapeResult` walks the per-site-class ladder. Honors `Policy` (paid_allowed / legal_constraints_blocked / geography_required), `WalkBudget` ceilings (`max_engines`, `max_cost_usd`, `timeout_s`), and the `engines_tried` dedup set. `RaceStep` entries are walked sequentially with a DEBUG log until Pack 9.
- `tests/test_router.py` — 13 tests covering happy path, empty-result advance, EngineError advance, unavailable-engine skip, AllEnginesFailed, unknown-engine skip, policy gating, budget halt, RaceStep skip, public `scrape()` delegation, failures-list, no-retry-within-walk, EngineError-non-propagation.
- `scrapefold.scrape(url, opts)` now delegates to `router.walk` instead of raising `NotImplementedError`.
- `tests/test_smoke.py` — the obsolete `NotImplementedError` smoke test is removed.
- Budget enforcement: 12 rounds of Codex review hardening. Key fixes: cost-budget skips engine (not halts walk), unavailable engines don't consume `max_engines` slot, timeout boundary uses `>=`, actual cost credits over estimate, `opts.engines` override respects all budget/policy gates, geography `()` means global.

### Added — release mechanics scaffolding

- `scripts/check-deps-fresh.sh` — pack-opening dep-floor nag: parses `pyproject.toml` lower bounds and warns when a dependency is more than 90 days behind PyPI stable.
- `scripts/check-changelog.sh` — PR-time gate: fails if `## [Unreleased]

### Added

- Bundle Enrichfold in the Scrapefold wheel, preserving both Python namespaces and both sets of console scripts. Add `scrapefold search`, `ask`, `places`, the `search` and `ask` MCP tools, and Python exports for answers, places and website contacts (SCRAPEFOLD-67).
- Add web-only Grok answers with streamed citations and Exa receipts that distinguish unknown cost from zero, including on empty searches (SCRAPEFOLD-67).

### Changed

- Both CLIs and MCP servers load private Scrapefold settings first and fill missing keys from the legacy Enrichfold file. Environment variables take precedence (SCRAPEFOLD-67).` is empty (no changes documented), scoped to the `[Unreleased]` section only.
- `scripts/check.sh` — version-equality gate added: reads dynamic version from `pyproject.toml` (via `tomli`) and asserts it matches `__init__.__version__`; prevents version drift between the two sources.
- `pyproject.toml` — `tomli` added as Python 3.10 compat dep for the version check; broken `obscura` and `brightdata` optional extras removed.

## [0.1.0a1] — 2026-05-22

### Added — S1.5 per-site-class escalation ladders

- `src/scrapefold/ladders.py` — full v3 design after three Codex review rounds.
  - `SiteClass` literal with 27 classes (LinkedIn ×5, Amazon ×2, social ×4, SERP ×3, easy content ×4, paywall_news, yandex_protected, anti-bot vendor ×4, js_spa, static_general).
  - Sum type for steps: `SequentialStep` + `RaceStep` (no more weak tuple of tuples).
    - `RaceStep` carries explicit `winner_policy`, `cancel_policy`, `cancel_grace_ms`, `budget_accounting` — race semantics are data, not router convention.
  - `LADDERS: dict[SiteClass, Ladder]` — per-class ordered tuple of steps.
  - `WalkBudget` — mutable walk state (elapsed_ms, cost_usd, engines_tried, **visited_site_classes** to block A→B→A reclassification loops, reclassifications, `MAX_RECLASSIFICATIONS=3`).
  - `BudgetExceeded` + `AllEnginesFailed` — typed exceptions surfaced to the router.
  - `Policy` + `DEFAULT_POLICY` — `paid_allowed`, `legal_constraints_blocked`, `geography_required`. Government class defaults to `paid_allowed=False`.
  - `is_step_allowed(step, policy)` and `check_budget(step, walk, ...)` — pure functions consumed by the router. `check_budget` accounts for **race fan-out** in the engine-count ceiling (Codex round-3 fix).
  - `_estimate_step_cost(step, avg_response_mb)` — converts `(estimated_cost_usd, billing_unit)` into per-call USD; `gb` billing scales with response size.
  - `URL_PATTERNS` + `classify_url` — ordered specific-first regex table, fallback `static_general`.
  - `GOLDEN_CORPUS` — 22 `(url, class)` rows pinning regex-order safety. The parametrized test `test_url_classification_golden_corpus` makes any reorder regression visible per-row.
  - `SIGNATURES` — response-content matchers (Cloudflare / Datadome / PerimeterX / Akamai cookies, body phrases, headers) for mid-walk reclassification by `detection.py` (S2). `min_matches=2` prevents single-phrase false positives.
- `src/scrapefold/engines/base.py` — extended `EngineCapabilities` with `estimated_cost_usd`, `billing_unit`, `avg_response_mb_estimate`, `geography`, `proxy_type`, `legal_constraints`, `default_timeout_s`. Added `PROBE_SCOPE: Literal["none", "per_url", "per_domain", "per_session"]` and default `async def probe(url) -> bool` returning `True`. Reddit's requests-engine override (`PROBE_SCOPE="per_domain"`) means a 50-URL crawl on reddit.com costs one probe, not 50.
- `src/scrapefold/engines/__init__.py` — `ENGINE_ALIASES`, `register_alias`, `resolve_alias`. Multi-mode engines (Bright Data Unlocker async/sync, Scrapling stealth/fast) register as distinct names; user-facing aliases route a bare `scrapling` to `scrapling_stealth`.
- `src/scrapefold/__init__.py` — re-exports `Policy`, `SequentialStep`, `RaceStep`, `WalkBudget`, `SiteClass`, `BudgetExceeded`, `AllEnginesFailed`, `classify_url`, `get_ladder`. Version bumped to `0.1.0a1`.
- `tests/test_ladders.py` — 59 tests covering structural well-formedness, 22-row golden corpus + completeness, `is_step_allowed` policy enforcement (paid/legal/geography), `check_budget` ceilings + race fan-out, sum-type defaults, multi-mode engine separation, `WalkBudget` visited-class loop guard, `_estimate_step_cost` billing-unit math.

### Changed

- Architecture overview (`docs/architecture/overview.md`) — replaced universal T0-T5 ladder narrative with per-class ladder description, race-step semantics, walk-time contracts.
- Golden rules (`docs/conventions/golden-rules.md`) — rewrote the escalation rule, added three new rules: "Ladders are data", "Multi-mode engines register as distinct names", "New URL pattern → new GOLDEN_CORPUS row".

### Deferred

Seven Codex round-3 implementation items tracked in `docs/TECH_DEBT.md`:

1. `budget_mode` wiring in the router (S7).
2. Race fan-out cost crediting when `budget_accounting="sum_all"`.
3. Per-engine `avg_response_mb` override wiring through `_estimate_step_cost`.
4. Race billing default re-examination once benchmarks land.
5. `avg_response_mb_estimate` default tuning per engine.
6. Engine-registration code must populate `ENGINE_ALIASES` (S2-S11).
7. Probe-cache implementation in the router (S7).

## [0.1.0a0] — 2026-05-22

### Added — S1 scaffold

- Package layout: `src/scrapefold/` with `options.py`, `result.py`, `engines/base.py`, lazy engine registry.
- `ScrapeOptions` dataclass — single unified parameter schema (language, country, render_js, wait_ms, stealth, premium_proxy, user_agent, custom_headers, cookies, output_format, take_screenshot, max_pages, max_depth, engines, parallel, timeout_s, skip_cache, extra).
- `ScrapeResult` dataclass — four format slots (`text`, `markdown`, `html`, `json`) + `screenshot_b64`, `meta`, `failures`, `elapsed_ms`, `cost_usd`.
- `ScrapeEngine` ABC with `EngineCapabilities` + `EngineError`. Base class handles option-stripping (DEBUG log, never raises), timing, error wrapping.
- Public `scrape()` and `crawl_site()` stubs in `__init__.py` (raise `NotImplementedError` until S7/S8).
- CLI scaffold (`scrapefold` console script via Typer).
- MCP server scaffold (`scrapefold-mcp` console script).
- Docs graph per HARNESS_BOOTSTRAP: `docs/README.md`, `docs/architecture/overview.md`, `docs/workflows/{development,testing}.md`, `docs/conventions/golden-rules.md`, `docs/tools/{agent-mode,scripts}.md`.
- Anti-bot escalation ladder documented (T0→T4 + stop rules + suspicious-content detection heuristics planned in `detection.py`).
- Golden rules: unified options, options-dropping-never-raises, ScrapeResult invariant (all four slots), escalate-and-stop, suspicious-detection-in-one-place, no vendor LLM SDK, lazy engine imports, async everywhere.
- Helper scripts: `scripts/check.sh`, `scripts/describe.sh`, `scripts/quick-test.sh`.
- GitHub Actions CI: lint + type-check + offline tests on Python 3.10/3.11/3.12; PyPI publish via trusted publishing on `v*` tag; opt-in `paid` and `network` test jobs via `workflow_dispatch`.
- Smoke tests + `ScrapeEngine` ABC contract tests.

[Unreleased]: https://github.com/mihailorama/scrapefold/compare/v0.23.1...HEAD
[0.23.1]: https://github.com/mihailorama/scrapefold/compare/v0.23.0...v0.23.1
[0.23.0]: https://github.com/mihailorama/scrapefold/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/mihailorama/scrapefold/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/mihailorama/scrapefold/compare/v0.20.1...v0.21.0
[0.20.1]: https://github.com/mihailorama/scrapefold/compare/v0.20.0...v0.20.1
[0.20.0]: https://github.com/mihailorama/scrapefold/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/mihailorama/scrapefold/compare/v0.18.2...v0.19.0
[0.18.2]: https://github.com/mihailorama/scrapefold/compare/v0.18.1...v0.18.2
[0.18.1]: https://github.com/mihailorama/scrapefold/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/mihailorama/scrapefold/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/mihailorama/scrapefold/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/mihailorama/scrapefold/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/mihailorama/scrapefold/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/mihailorama/scrapefold/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/mihailorama/scrapefold/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/mihailorama/scrapefold/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/mihailorama/scrapefold/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/mihailorama/scrapefold/compare/v0.9.2...v0.10.0
[0.9.2]: https://github.com/mihailorama/scrapefold/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/mihailorama/scrapefold/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/mihailorama/scrapefold/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/mihailorama/scrapefold/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/mihailorama/scrapefold/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/mihailorama/scrapefold/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/mihailorama/scrapefold/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/mihailorama/scrapefold/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/mihailorama/scrapefold/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/mihailorama/scrapefold/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/mihailorama/scrapefold/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/mihailorama/scrapefold/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/mihailorama/scrapefold/compare/v0.1.0a4...v0.1.0
[0.1.0a4]: https://github.com/mihailorama/scrapefold/compare/v0.1.0a3...v0.1.0a4
[0.1.0a3]: https://github.com/mihailorama/scrapefold/compare/v0.1.0a2...v0.1.0a3
[0.1.0a2]: https://github.com/mihailorama/scrapefold/compare/v0.1.0a1...v0.1.0a2
[0.1.0a1]: https://github.com/mihailorama/scrapefold/compare/v0.1.0a0...v0.1.0a1
[0.1.0a0]: https://github.com/mihailorama/scrapefold/releases/tag/v0.1.0a0
