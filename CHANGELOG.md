# Changelog

## 0.14.0 — 2026-12-13

- Add `dataforseo` (live Google SERP) and `dataforseo_standard` (standard
  queue, polls until done, for batch jobs), and `searchapi` (SearchApi.io).
- Add `google`: the cheapest ready Google provider (serper, scrapingdog,
  dataforseo, brightdata, searchapi, serpapi_google) with fallback on error.
  The default search uses it instead of every keyed Google provider, so a
  query is paid once. `doctor` and `list-engines` show the order.
- Opaque Google redirect links (`/goto`, `/url`) are resolved where Google
  allows it, otherwise kept.
- `serpapi_yandex` and `dataforseo_standard` no longer run in the default
  search; name them to use them.

## 0.13.0 — 2026-12-13

- Add the `brightdata` search engine: Google through the Bright Data SERP API
  (`BRIGHTDATA_API_KEY`, `BRIGHTDATA_SERP_ZONE`). Google `goto` redirect links
  are resolved where Google allows it, otherwise kept.

## 0.12.0 — 2026-12-13

- `enrichfold ask`: a cited answer from Perplexity (`sonar` by default) or
  Gemini with Google Search grounding (`gemini-4-neon` by default), also OpenAI
  and OpenRouter with `--model`. The MCP `answer` tool gets the same defaults
  and an `answer` field.
- Keys from `~/.config/enrichfold/env` (or `ENRICHFOLD_ENV_FILE`), refused
  when group- or world-accessible. `doctor` shows the file and ready answer
  engines.
- Stable `--json` for agents: `search` returns `{query, results: [{engine,
  engines, title, url, snippet, score}]}` (was a bare list), errors return
  `{error}` with exit code 1. `--help` has agent examples.
- `httpx` is now a core dependency, so `uv tool install enrichfold` can search.
- DuckDuckGo: new endpoint, and its bot check is reported as an error instead
  of empty results.
- Add `find_places`: businesses in a circle from Google Maps through ScrapingDog
  or SerpAPI, with tile splitting past the ~120-place cap per search, a
  required request budget, and a Maps link as the source of every place.
- Add `find_places_browser`: the same places from maps.google.com in headless
  Chromium, no API key (`enrichfold[browser]`). Stops on a CAPTCHA.
- Add `enrichfold.contacts`: emails, phones, social profiles, tax and registry
  IDs, legal name and legal address from a business's website and its
  contact and legal pages, each with the page it came from.

- Add `GrokAnswerEngine`: a cited answer from Grok's web and X search through
  the signed-in `grok` CLI (Grok subscription, no API key), also as the `grok`
  engine of the MCP `answer` tool. A spent subscription quota (HTTP 402)
  raises the new `AnswerEngineUnavailable`, a `SearchEngineError`.

## 0.11.1 — 2026-12-04

- `enrichfold mcp` runs the MCP server, so `uvx --with mcp enrichfold mcp`
  works without a local install. Listed in the official MCP Registry as
  `io.github.Mihailorama/enrichfold` (`server.json`).

## 0.11.0 — 2026-12-04

- Add the `enrichfold` CLI (`search`, `list-engines`, `doctor`, `install`) and
  the `enrichfold-mcp` stdio MCP server with `search`, `list_engines` and
  `answer` tools (`pip install "enrichfold[mcp]"`, works with mcp 1.x and 2.x).
- `enrichfold install claude|codex|cursor|vscode|generic` registers the server
  in a client. Agent instructions at
  https://enrichfold.com/install.md.

## 0.10.0 — 2026-11-27

- Add the `twingly` news search engine (Twingly News Search API,
  `TWINGLY_API_KEY`). `opts.country` maps to `locations`; other body fields go
  through `twingly_*` extras; hits keep the full article document in `raw`.

## 0.9.0 — 2026-11-14

- Add SERP engines ported from ai-utils: `jina` (s.jina.ai), `serpapi_google`,
  `serpapi_yandex`, `scrapingdog` and `outscraper` (google-search-v3), with
  ai-utils' request parameters.
- Add answer engines with citations: `PerplexityAnswerEngine`,
  `GeminiAnswerEngine` (Google Search grounding), `OpenAIAnswerEngine`
  (Responses `web_search`) and `OpenRouterAnswerEngine` (`:online`). The model
  is required and the provider call is injectable.
- Add `scripts/parity_ai_utils.py`, a live comparison with ai-utils' output.
- Vendor HTTP errors raise with the status and the start of the body, never the
  request URL, so API keys stay out of exceptions and logs. Importing the search
  engines masks `api_key=` values in the `httpx` logger's request lines.

## 0.8.0 — 2026-11-12

- Add the `keenable` web search engine (`KEENABLE_API_KEY`; keyless public
  endpoint when selected explicitly without a key). Site, excluded-domain,
  publish-date and index-date filters pass through `keenable_*` extras; hits
  keep `published_at` and `acquired_at` in `raw`.
- Fix the `KeenableProvider` README example to read `snippet`; Keenable's
  `description` field is deprecated and always empty.

## 0.7.0 — 2026-09-26

- Add `TregClient` for JSON catalog calls with token/org authentication, a
  per-call spending ceiling, and actual cost/call/provider metadata.
- Add `TregProvider` for People search, company enrichment, email lookup,
  and other catalog sources. Applications explicitly map responses to claims.
- Add `treg` web search via `treg.web.search`; Scrapefold uses this same API.
- Report pending async calls without automatically resubmitting paid tasks.
- Preserve provider metadata in research runs, including Treg call receipts.

## 0.6.0 — 2026-09-25

- Add optional multi-engine web search with Exa, Parallel, You.com, Tavily,
  Linkup, Seltz, TinyFish, Nimble, Browserbase, Serper, and DuckDuckGo.
- Add `WebSearchProvider` to map search sources to provenance-bearing claims.
- Add optional `ScrapefoldScrapeProvider` for page-backed research. Scrapefold
  now delegates its public `search()` API to Enrichfold.
- Include the previously unreleased `GroundingValidator` and `find_citations`
  additions described below.

### Grounding changes prepared as 0.5.0 (not published separately)

- Add `GroundingValidator`, an optional `EvidenceValidator` adapter that grounds
  a provider-asserted claim value (and its evidence attribute values) against
  the text of its own `source_url`, fetched through a caller-supplied
  `fetch(url) -> str` callable. Enrichfold's core still makes no network calls
  and gains no HTTP client.
- Add `find_citations`, a stdlib-only two-pass exact-then-normalized substring
  matcher returning coverage; a port of Scrapefold's citation algorithm vendored
  into the adapter so enrichfold keeps no dependency on Scrapefold.
- Verdicts preserve provenance: `accepted` when the value is grounded,
  `rejected` when absent, and `needs_review` on partial coverage, an
  ungroundable value, or a fetch failure (fetch errors never propagate).

## 0.4.0 — 2026-09-09

- Add `KeenableProvider`, a synchronous Keenable web-search adapter for
  `ResearchEngine` that reads `KEENABLE_API_KEY` or an explicit key.
- Keep claim extraction caller-owned so search snippets cannot silently become
  accepted enrichment facts.
- Add end-to-end provider coverage and live validation against the Keenable API.

## 0.3.0 — 2026-08-20

- Add `ResearchEngine`: concurrent, provider-neutral research orchestration
  with deterministic claim reconciliation.
- Add pre-spend generic unit budgets. Providers are skipped before they start
  when their reservation would exceed the configured limit.
- Add optional evidence-validation hooks that retain provenance while routing
  weak sources to review or rejecting them from resolution.
- Surface explicit `completed`, `partial`, `needs_review`, and `failed` run
  states along with provider outcomes and missing requested fields.

## 0.2.0 - 2026-08-20

- Added provenance-bearing `Claim` contracts and deterministic claim
  reconciliation.
- Made contradictory values and inferred claims explicit `needs_review` gates.
- Added offline, fail-closed company identity resolution for corporate email
  domains and supplied websites.
- Preserved the 0.1 provider protocol and the simple `EnrichmentPipeline` API;
  pipeline results now expose `review_fields` when provider values disagree.

## 0.1.0 - 2026-08-20

- Initial provider-neutral, provenance-first enrichment core.
