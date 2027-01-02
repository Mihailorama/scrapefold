# Enrichfold

<!-- mcp-name: io.github.Mihailorama/enrichfold -->

Provider-neutral, provenance-first entity enrichment for people and companies.

[Website](https://scrapefold.com/) · [PyPI](https://pypi.org/project/scrapefold/) · [npm](https://www.npmjs.com/package/@mihailorama/enrichfold)

`enrichfold` has an offline-first enrichment core and web search. It ships inside the `scrapefold` package. Applications supply credentials. Search engines include Exa, Parallel,
You.com, Tavily, Linkup, Seltz, SproutsData, TinyFish, Nimble, Browserbase, Serper, Keenable,
Jina, SerpApi (Google, Yandex, Bing), Scrapingdog, Outscraper, Twingly News, DuckDuckGo, and Treg.
Answer engines (Perplexity, Gemini grounding, OpenAI web search, OpenRouter
`:online`, Grok web search) return an answer with its citations. Optional Keenable, Treg catalog, and Scrapefold page adapters are also available.
Every accepted attribute retains its source
URL, observation time, and confidence, so downstream systems can decide whether a
result is suitable for an automated action or requires review.

```python
from enrichfold import Entity, EnrichmentPipeline, Evidence

class CompanyProvider:
    def discover(self, entity):
        return [Evidence(
            source_url="https://example.com/team",
            observed_at="2026-08-20T12:00:00Z",
            confidence=0.94,
            attributes={"industry": "software", "company_size": "51-200"},
        )]

company = Entity.company(domain="example.com")
result = EnrichmentPipeline([CompanyProvider()]).enrich(company)
print(result.attributes["industry"].value)  # software
```

## Evidence, conflicts, and review gates

The core keeps provider I/O in adapters. It turns supplied
evidence into deterministic decisions while retaining disagreements for a human
approval flow. A conflicting value is never silently accepted:

```python
from enrichfold import Claim, Evidence, reconcile_claims

result = reconcile_claims([
    Claim(
        field="industry",
        value="software",
        evidence=Evidence(
            source_url="https://acme.example/about",
            observed_at="2026-08-20T12:00:00Z",
            confidence=0.91,
        ),
    ),
    Claim(
        field="industry",
        value="retail",
        evidence=Evidence(
            source_url="https://directory.example/acme",
            observed_at="2026-08-20T12:00:00Z",
            confidence=0.88,
        ),
    ),
])

industry = result.fields["industry"]
assert industry.value == "software"          # stable suggested value
assert industry.status == "needs_review"     # do not automate an action
assert result.requires_review is True
```

`Claim(kind="inferred", ...)` also requires review even with no competing
claim. This distinction makes it possible to keep model-produced hypotheses
without presenting them as observed facts.

## Multi-provider research runs

`ResearchEngine` is the boundary for applications that call several research
providers. It runs caller-owned adapters concurrently, reserves generic units
before starting work, retains each provider outcome, and returns an explicit
coverage/review state. It does not make network calls itself.

```python
from enrichfold import (
    Claim,
    Evidence,
    Entity,
    ProviderOutput,
    ProviderSpec,
    ResearchBudget,
    ResearchEngine,
)

def official_site(entity):
    # The host application owns this adapter, its HTTP client, and credentials.
    return ProviderOutput(
        claims=(Claim(
            field="industry",
            value="software",
            evidence=Evidence(
                source_url="https://example.com/about",
                observed_at="2026-08-20T12:00:00Z",
                confidence=0.9,
            ),
        ),),
        usage_units=2,
    )

result = ResearchEngine(
    [ProviderSpec("official-site", official_site, reserved_units=2)],
    budget=ResearchBudget(max_units=5),
).run(Entity.company(domain="example.com"), requested_fields=("industry",))

assert result.status in {"completed", "partial", "needs_review", "failed"}
assert result.budget.reserved_units == 2
```

An optional `EvidenceValidator` can return `EvidenceVerdict("needs_review",
reason)` for a weak source or `EvidenceVerdict("rejected", reason)` to keep
it out of resolution. In either case, the result preserves the original claim,
source URL, and verdict in `evidence_assessments`.

## Ad signals and Russian company cards

See [ad sources and the advertiser lookup example](ad-signals.md) for private file configuration, report coverage and field provenance.

## Keenable search provider

`KeenableProvider` uses the same REST search contract as Scrapefold's Keenable
engine. It reads `KEENABLE_API_KEY` by default and performs one search per entity.
Because search results are sources rather than verified attributes, the caller maps
them to claims explicitly:

```python
from enrichfold import (
    Claim,
    Entity,
    Evidence,
    KeenableProvider,
    ProviderSpec,
    ResearchEngine,
)

def claims(entity, results):
    for result in results:
        yield Claim(
            field="summary",
            value=result["snippet"],
            kind="inferred",
            evidence=Evidence(
                source_url=result["url"],
                observed_at=result["acquired_at"],
                confidence=0.8,
                provider="keenable",
            ),
        )

provider = KeenableProvider(
    lambda entity: f'{entity.identifiers["domain"]} company',
    claims,
)
result = ResearchEngine([
    ProviderSpec("keenable", provider, reserved_units=1),
]).run(Entity.company(domain="example.com"), requested_fields=("summary",))
```

## Web search and Scrapefold pages

By default, search returns as soon as all engines finish. After five seconds,
it cancels any remaining engines once at least three engines have each returned
one or more hits. Empty responses and errors do not count toward the three.
Cancelled attempts have `ok=False`, elapsed `ms`, an error and zero results.
Specify `SearchOptions(engines=...)` or `--engines` to wait for every named engine.

Jina search uses [`X-Respond-With: no-content`](https://docs.jina.ai/openapi.json)
to get titles, URLs and snippets without fetching each page. The raw search
results no longer include full page content, links or images.

For an audit record, use `run = await search_detailed(query, opts)` from `enrichfold.search`.
`run.results` contains the same fused results as `search()`. Each entry in `run.engines`
records the engine, elapsed `ms`, `ok`, `error`, and the number of hits (`results`) before
fusion. `cost_units` is the reported USD cost, an explicit per-call estimate on success,
or `None` if unknown. The `google` engine records one attempt including fallback time
and uses the answering provider's cost. If every engine fails, the detailed call returns the attempts
with empty results. `search()` and the CLI keep their existing errors. Successful
`enrichfold search --json` output includes the same stats in a top-level `engines` list.

Install `scrapefold` to use both search and URL fetching. The async
`ExaSearchEngine.search_with_receipt(query, opts)` returns ranked hits and
`cost_usd_micros`, even for empty results. A missing cost is `None`, distinct from zero.
The caller decides which results
substantiate claims:

```python
from enrichfold import ScrapefoldScrapeProvider, WebSearchProvider
from enrichfold.search import SearchOptions, search

# await search("example.com company", SearchOptions(engines=("parallel", "tavily")))
# Keenable reads KEENABLE_API_KEY (keyless public tier when selected without one);
# filters pass through `extra`, and each hit's `raw` keeps published_at/acquired_at:
# await search("annual report", SearchOptions(engines=("keenable",),
#     extra={"keenable_site": "sec.gov", "keenable_published_after": "1y"}))
provider = WebSearchProvider(
    query=lambda entity: f'{entity.identifiers["domain"]} company',
    map_results=claims,  # same (entity, results) mapper as KeenableProvider
    engines=("parallel", "tavily"),
    usage_units=2,
)

page_provider = ScrapefoldScrapeProvider(
    url=lambda entity: f'https://{entity.identifiers["domain"]}/about',
    map_result=map_page,  # (entity, page) -> claims
    engines=("firecrawl",),
    usage_units=1,
)
```

Each result passed to `map_results` has `url`, `title`, `description`,
`engines`, and `acquired_at`. Pass `usage_units` and reserve at least that many
units in its `ProviderSpec` when enforcing a research budget. The page mapper
receives `url`, `text`, `markdown`, `html`, `json`, `engine`, and `acquired_at`.

### Ground a value in search results

```python
from enrichfold.search import ground_value, search

results = await search("North Works products")
evidence = ground_value("North Works, solar panels", results)
if evidence:
    print(evidence.url, evidence.source_date, evidence.support_count, evidence.confidence)
```

`ground_value` checks the combined title and snippet of each result without
fetching pages. It ignores case and collapses whitespace. Every comma-separated
part must occur in the same result. The returned `enrichfold.search.Evidence`
uses the best-ranked match's URL, title, snippet and publication date
(`source_date`). Its `provider` tuple lists all engines that returned that URL.

Each supporting result counts once, even if several engines found it.
Confidence is 0.7 for one result, plus 0.1 per additional result, capped at
0.95. With no match, the helper returns `None`. Callers decide whether to use
a fallback confidence of 0.3.

`SearchResult.published_at` is the earliest known publication date for the URL
in `YYYY-MM-DD` format. Missing, invalid or relative dates stay `None`.
`search --json` includes `published_at` only when known.

## Answer engines with citations

An answer engine asks a web-grounded model and returns an `AnswerResult`:
`text`, `citations` (each `url`, `title`, `snippet`), `engine`, `model`, and the
vendor's `raw` reply. The model is always the caller's explicit choice. Requests
match the ones ai-utils sends (prompts, temperature, token limits):

```python
from enrichfold.search import GeminiAnswerEngine, PerplexityAnswerEngine

result = await PerplexityAnswerEngine("sonar-pro").answer("Acme Corp headquarters")
# PERPLEXITY_API_KEY; also GeminiAnswerEngine (GEMINI_API_KEY), OpenAIAnswerEngine
# (OPENAI_API_KEY), OpenRouterAnswerEngine (OPENROUTER_API_KEY, ":online" appended).

async def call(url, body):  # your transport: keys, retries, model fallbacks
    ...  # POST body to url, return the vendor's JSON reply

result = await GeminiAnswerEngine("gemini-3.8-flash", call=call).answer("Acme Corp")
```

Gemini citations are Google's grounding redirect URLs with domain titles.

`GrokAnswerEngine("grok-4.7")` needs no key: it runs the signed-in
`grok` CLI headless on a Grok subscription, uses only `web_search` and reads citations from streamed `web_search_result` blocks. The subscription quota is
weekly and shared with interactive use. When it is spent the engine raises
`AnswerEngineUnavailable` (a `SearchEngineError`), so move on to another engine.

SERP engines from ai-utils read `JINA_API_KEY`, `SERPAPI_API_KEY`,
`SCRAPINGDOG_API_KEY` and `OUTSCRAPER_API_KEY` (ai-utils' `JINAAI_API_KEY`,
`SERAPI_API_KEY` and `PERPLEXITYAI_API_KEY` names also work).
The `twingly` news engine reads `TWINGLY_API_KEY` (a trial key allows 100 requests).
`scripts/parity_ai_utils.py` compares live results with a saved ai-utils output.

With `LURKAPI_API_KEY`, use `--engine lurkapi` for X posts or set `SearchOptions(engines=("lurkapi",), extra={"lurkapi_platform": "instagram"})` for Instagram Reels.

### Social Fetch

With `SOCIALFETCH_API_KEY`, run `enrichfold search "coffee" --engine socialfetch --json`
for X posts. Social Fetch only runs when named. In Python, select the platform with
`SearchOptions(engines=("socialfetch",), extra={"socialfetch_platform": "linkedin"})`.
Set `socialfetch_platform` to `x` (default, also `twitter`) for X posts, `linkedin` for
LinkedIn posts or `instagram` for Reels. Each hit retains the original author in
`raw["author"]` for posts or `raw["owner"]` for Reels when available.

One [page](https://www.socialfetch.dev/openapi.json) costs
[2 credits for X, 5 for LinkedIn or 1 for Reels](https://www.socialfetch.dev/pricing.json)
as of 2027-01-02. The [X overview](https://www.socialfetch.dev/docs/platforms/twitter)
lists 1 credit, but the [endpoint reference](https://www.socialfetch.dev/docs/api/v1/twitter/search/get)
and pricing file both list 2.

The engine skips the paid Instagram country filter and never requests
another page. Even an empty page can cost credits. `search_detailed()` and CLI JSON
report `meta.creditsCharged` as `engines[].credits_charged` when supplied.
[HTTP 402](https://www.socialfetch.dev/docs/errors) means the balance or monthly key limit is exhausted.

## Businesses in an area (Google Maps)

`find_places` searches a circle and returns a Maps link, name, category,
phone, website, address, coordinates, rating and review count when available.
The `google` provider uses the Maps web search directly. It needs no API key or
browser. Opening hours and current status, when available, are in
`place.raw["opening_hours"]` and `place.raw["business_status"]`.

```python
from enrichfold.search import find_places

result = await find_places(
    "club de pádel", 39.4699, -0.3763, 3000,  # query, centre, radius in metres
    provider="google",
    max_requests=10,
    language="es",
)
for place in result.places:
    print(place.name, place.phone, place.website, place.source_url)
```

```bash
scrapefold places dentist --lat 39.4699 --lng -0.3763 --radius-m 1000 --provider google --max-requests 10 --json
```

Choose a provider explicitly. The paid options are `scrapingdog`
(`SCRAPINGDOG_API_KEY`) and `serpapi` (`SERPAPI_API_KEY`). Each page counts as
one request. Results are filtered to the circle and deduplicated by `cid`.

Google can return nearby places several pages after showing distant ones.
The free route reads up to ten pages of 20 per tile. It splits a tile into
four if at least half the first page was local and six or more pages were
full. Paid routes stop at six pages or when most of a page is outside the tile.
`truncated` flags a request or depth limit that prevented further coverage.

If Google blocks the request or the response becomes unreadable, the free
route logs the switch and tries the browser for the same circle. It keeps
places already found and sets `truncated=True` because the browser covers
one view. Failed search requests and detail pages count toward the budget.
With no budget left, the browser reads only the list. If the browser is
unavailable or fails, places already found are returned with
`truncated=True`. With none found, `SearchEngineError` reports both reasons.
No paid provider runs automatically.

The request format and field positions come from
[gosom/google-maps-scraper](https://github.com/gosom/google-maps-scraper)
(MIT). The tile-splitting idea comes from
[google-maps-leads-scraper](https://github.com/userisaziz/google-maps-leads-scraper)
(MIT).

### Search one map view in a browser

`find_places_browser` reads the list in headless Chromium
(`pip install "scrapefold[browser]"`, then `playwright install chromium`).
It returns the same `Place` records and counts detail pages opened in `requests`.

```python
from enrichfold.search import find_places_browser

result = await find_places_browser("cafetería", 39.4699, -0.3763, 400, language="es")
```

It covers one map view (about 120 places at most), answers the cookie screen
with "Reject all", and raises if Google shows a CAPTCHA on the search page.

### Emails, phones and company IDs from the website

`contacts_for` reads each website's home page and up to three linked contact,
legal and about pages (`/contacto`, `/aviso-legal`, `/impressum` ...) and
returns emails, phones, social profiles, tax and registry IDs (CIF, NIF, VAT,
ИНН ...), the legal name and the legal address. Each value keeps the page it
was found on:

```python
from enrichfold.contacts import contacts_for

contacts = await contacts_for(p.website for p in result.places)
for site, found in contacts.items():
    for c in found:
        print(site, c.kind, c.label, c.value, c.source_url)
```

It reads what the site prints. It does not check that a mailbox exists or that
an ID is valid.

## Treg: people, companies, and other catalog sources

Install `scrapefold` and supply `TREG_TOKEN`.
`TregClient` calls JSON endpoints from the [live catalog](https://treg.to/catalog).
It preserves the provider's response and returns the billed cost, call ID,
and serving provider from Treg's headers:

```python
from enrichfold import TregClient

response = await TregClient().call(
    "treg.people.search",
    request={"company_domain": "example.com", "title": "CTO", "limit": 5},
    max_cost_usd=0.05,
    timeout_s=90,
)
people = response.data["output"]["people"]
print(people, response.cost_usd, response.served_by)
```

Use `TregProvider` to put a catalog source into `ResearchEngine`:

```python
from enrichfold import TregProvider

provider = TregProvider(
    "treg.people.search",
    request=lambda entity: {"company_domain": entity.identifiers["domain"], "limit": 5},
    map_response=map_people,  # (entity, original JSON) -> evidence-backed claims
    max_cost_usd=0.05,
    usage_units=1,
)
# ProviderSpec("treg-people", provider, reserved_units=1)
```

The same adapter accepts company enrichment, email lookup, SEO, and social
JSON endpoints: choose the endpoint ID and its native request from the catalog.
For GET endpoints, `request` becomes query parameters; `params` also supports
query parameters alongside a POST body. Identity tokens require `org=` or
`TREG_ORG`; organization tokens need only `TREG_TOKEN`.

People rows remain provider-specific, and the response may name ignored
filters in `_treg`. The mapper owns claim selection and source URLs.
`ProviderRun.metadata` retains the endpoint, call ID, upstream provider, and
actual cost. `usage_units` remains the research engine's generic budget unit;
`max_cost_usd` is the separate server-enforced dollar ceiling (default $1).
HTTP 202 pending tasks report their call ID and are not resubmitted or polled
automatically. Binary media endpoints are outside this JSON adapter.

For ordinary web search, use `SearchOptions(engines=("treg",))`, which calls
`treg.web.search`. Scrapefold handles URL retrieval with `treg.web.extract`.

## Grounding validator

`GroundingValidator` is an optional `EvidenceValidator` that checks a
provider-asserted value against the actual text of its own source page. The
default engine behaviour is to trust provider values (the verdict is literally
`accepted, "no validator configured"`); this adapter closes that gap.

It is a standalone, opt-in adapter like `KeenableProvider`: enrichfold's core
never imports it and never gains an HTTP client. The adapter does I/O only
through a caller-supplied `fetch(url) -> str` callable, so "core never fetches"
stays true. Wire in a Scrapefold-backed fetch (or any other):

```python
from enrichfold import GroundingValidator, ProviderSpec, ResearchEngine, Entity
import scrapefold

validator = GroundingValidator(lambda url: scrapefold.scrape_sync(url).text)

result = ResearchEngine(
    [ProviderSpec("official-site", official_site, reserved_units=2)],
    evidence_validator=validator,
).run(Entity.company(domain="example.com"), requested_fields=("industry",))
```

For each claim the validator fetches `claim.evidence.source_url` and grounds
`claim.value` (and any `evidence.attributes` values) in the returned text:

- `accepted` when the value is found (coverage reaches `min_accept_coverage`,
  all values by default).
- `rejected` when no value is found - it is kept out of resolution.
- `needs_review` when only some values are found, when there is no groundable
  value, or when the fetch fails. A fetch failure never raises: it becomes a
  review verdict with a redacted reason.

The adapter adds no claims - it only returns a verdict, so it "must not perform
hidden enrichment" holds. As with any validator, the original claim, source
URL, and verdict are preserved in `evidence_assessments`.

The matching is done by `find_citations(text, targets)`, a stdlib-only,
two-pass exact-then-normalized substring matcher returning coverage. It is a
port of Scrapefold's citation algorithm.

## Company identity gate

Before a caller enriches or acts on a company, use the offline identity gate.
It is deliberately conservative: free mailboxes, invalid sites, domain
conflicts, and corporate domains that do not exactly match the name receive a
review status. Applications can pass separately verified site metadata when
they have it.

```python
from enrichfold import derive_company_identity

identity = derive_company_identity(
    email="hello@acme.example",
    company_name="Acme",
    website="https://www.acme.example/about",
)

assert identity.status == "verified"
assert identity.canonical_domain == "acme.example"
```

## Design boundaries

- Core reconciliation and identity APIs make no network calls; explicit provider
  adapters such as `KeenableProvider` may do so.
- No inferred facts: a field is returned only when a provider supplies evidence.
- Conflicts have a deterministic suggested value but are marked `needs_review`.
- Inferred claims are always marked `needs_review`.
- Multi-provider runs reserve caller-defined generic units before execution and
  expose partial coverage rather than hiding failed or skipped providers.
- Optional source-policy hooks can accept, reject, or route evidence to review.
  `GroundingValidator` uses only a caller-supplied fetch callable; the optional
  search package performs network calls only when explicitly invoked.
- Company identity is verified only through an exact name/domain match or
  caller-supplied, independently verified same-domain site metadata.
- Built-in search adapters and caller-owned providers can be combined with public
  data APIs, browser tools, or internal approved sources.

The package intentionally does not decide whether a review is approved or run
an action after one; persistence, permissions, UI, and provider-specific claim
extraction stay with the host application.

## Installation

### Python

```bash
pip install scrapefold
```

### CLI for agents (one search layer instead of many MCP servers)

```bash
uv tool install --python 3.11 "scrapefold[mcp]"   # puts enrichfold on PATH
enrichfold doctor                                  # env file, engines with keys
enrichfold search "acme corp pricing" --json
enrichfold ask "who founded Acme Corp?" --json     # Perplexity sonar, cited
enrichfold ask "latest Acme news" --engine gemini --json   # Gemini Neon + Google Search
```

Keys come from environment variables or from `KEY=VALUE` lines in
`~/.config/scrapefold/env`, then `~/.config/enrichfold/env` (overrides `SCRAPEFOLD_ENV_FILE` and `ENRICHFOLD_ENV_FILE`). Each file
must be `chmod 600`: if its group or others have any permission, it is not read
and `doctor` says why. Environment variables win over the file. Standard names:
`EXA_API_KEY`, `KEENABLE_API_KEY`, `JINA_API_KEY`, `TAVILY_API_KEY`,
`SERPER_API_KEY`, `PERPLEXITY_API_KEY`, `GEMINI_API_KEY`, `BRIGHTDATA_API_KEY`
with `BRIGHTDATA_SERP_ZONE` (the SERP zone name), and the rest listed by
`enrichfold list-engines`.

### Google results with fallback

`--engines google` tries configured providers in order of entry price until
one answers. Run `enrichfold doctor` to see the order. The default search
uses this same fallback and runs Outscraper separately if configured.

Prices checked on 2026-12-29 for 1,000 searches of up to 10 results.
See the [comparison and sources](https://scrapefold.com/tools/#comparison)
for plan conditions and free allowances.

| Engine | Entry | Lowest public rate | Keys |
|---|---|---|---|
| `serper` | $1.00 | $0.30 | `SERPER_API_KEY` |
| `scrapingdog` (Light) | $1.00 | $0.136 | `SCRAPINGDOG_API_KEY` |
| `brightdata` | $1.50 | $1.30 for extra requests on Scale | `BRIGHTDATA_API_KEY`, `BRIGHTDATA_SERP_ZONE` |
| `dataforseo` (live) | $4.00 | $4.00 | `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD` |
| `searchapi` | $4.00 | $1.00 | `SEARCHAPI_API_KEY` |
| `serpapi_google` | $25.00 | $2.75 reserved on top of $3,750/month | `SERPAPI_API_KEY` |

`dataforseo_standard` uses the standard queue at $1.20 per 1,000 searches
and can take minutes. Both DataForSEO rates include the default check for
poisoned results on the first page. Deeper queries cost extra.
Name the queue explicitly for batch jobs. Use `serpapi_yandex` or
`serpapi_bing` with `SERPAPI_API_KEY` to search Yandex or Bing explicitly.

`octen` ($1 per 1K, `OCTEN_API_KEY`) joins the default search when its key is set.
`perplexity` and `firecrawl` run only when named, because hosts often hold those keys
for answers and page fetches. `perplexity` returns ranked pages without a generated
answer and uses the $1 per 1K fast index. Pass `extra={"perplexity_search_type": "web"}`
for the $5 index. `firecrawl` charges two credits per ten results. Prices read on
2026-12-30.

The `brightdata` engine searches Google through the Bright Data SERP API. Many
Google result links are `google.com/goto` redirects. The engine resolves them,
but Google refuses that from some datacenter IPs, and then the `goto` link is
kept: it still opens the result in a browser.

`--json` output is stable:

- `search`: `{"query", "results": [{"engine", "engines", "title", "url", "snippet", "score"}]}` with optional `published_at` per result and an optional top-level `engines` list of per-engine stats
- `ask`: `{"engine", "model", "answer", "citations": [{"url", "title", "snippet"}]}`
- errors: `{"error": "..."}` on stdout and exit code 1

`ask` defaults to `sonar` for Perplexity, `gemini-4-neon` for Gemini (about
1-2 minutes per answer; `--model gemini-3.8-flash` is faster), `gpt-6.3-astra`
for OpenAI, `openai/gpt-6.3-astra` for OpenRouter and `grok-4.7` for Grok.
Gemini citation URLs are Google's grounding redirect links.

### MCP server

```bash
enrichfold install claude   # or codex, cursor, vscode, generic
```

`enrichfold mcp` (also `enrichfold-mcp`) is a stdio MCP server with three
tools: `search` (fused multi-engine results), `list_engines` (key status) and
`answer` (cited answer from Perplexity, Gemini, OpenAI, OpenRouter or Grok,
same model defaults as `ask`). It reads the same env file. Agent setup instructions:
https://scrapefold.com/enrichfold/install.md

### TypeScript / Node.js

The TypeScript companion currently exposes the same offline company identity
gate. It is intentionally a normal npm dependency, rather than a Python
subprocess hidden inside a web application:

```bash
npm install @mihailorama/enrichfold
```

Its provider runtime will follow as a compatible TypeScript surface; Python and
TypeScript package versions are released independently.

## Development

```bash
uv run --with pytest pytest -q
python -m build
```

## License

MIT.

## LeadOcean

[Search people, enrich a LinkedIn profile or work email, and look up companies](people-search.md#leadocean)
with `LEADOCEAN_API_KEY`. Size a search for free before requesting records.

## SproutsData

Set `SPROUTS_API_KEY` for [SproutsData](https://dashboard.sproutsdata.ai/docs/for-agents).
Every request can spend workspace credit. Only an explicit engine selection
uses it. Each search requests one category, defaulting to news.

```sh
scrapefold search "climate tech" --engines sproutsdata --json
scrapefold search "funding_round: climate tech" --engines sproutsdata --json
scrapefold search "job_opening: data engineer" --engines sproutsdata --json
```

Python callers can set `SearchOptions.extra["sproutsdata_category"]` to
`news_article`, `funding_round` or `job_opening`. Results without an HTTP(S)
source link are omitted from URL-based search.

For enrichment, pass `SproutsDataProvider(map_results)` to the research engine.
Use `Entity.company(domain="example.org")` or supply `linkedin_url` or a
SproutsData `id` for either a person or a company. The mapper receives the
entity and a tuple of matching records and returns claims with evidence.
Check for ambiguous matches before asserting a field. A miss skips mapping
and records `found="false"` with no claims. Provider metadata retains
`request_id`, `as_of`, and the reported `charged_usd` and `credits_charged`
when available. One lookup counts as one usage unit.

See the [OpenAPI schemas](https://dashboard.sproutsdata.ai/openapi.json)
for request and response fields.

## Monid catalog

Set `MONID_API_KEY`. Discovery and inspection read catalog metadata.
Only an explicit run, research provider or [Reddit search](../tools/reddit.md)
can call a paid endpoint. No default ladder uses Monid.

```python
from enrichfold import MonidClient

client = MonidClient()
catalog = await client.discover("reddit")
details = await client.inspect("litescrape", "/reddit/search")
# Paid when executed
result = await client.run("litescrape", "/reddit/search", {"q": "asyncio", "limit": 1},
                          max_cost_usd=0.00015)
print(result.run_id, result.cost_usd)
```

Each run checks [inspect](https://monid.ai/docs/api/inspect.md) first.
Only fixed per-call USD prices within the limit are accepted. This is a
client-side estimate check. [Run](https://monid.ai/docs/api/run.md) has no
server-side cap. Missing settlement data leaves cost unknown. On timeout,
[check the existing run](https://monid.ai/docs/api/runs/get.md) by ID.
A submission timeout can occur before an ID arrives. Avoid retrying it.

Use `MonidProvider(provider, endpoint, request, map_response, max_cost_usd=...)`
with ResearchEngine. Supply a request mapping or a function of the entity.
The mapper receives the entity and provider output and returns claims. Run
metadata includes the run ID and actual USD charge when reported.
Live behavior remains unverified.
