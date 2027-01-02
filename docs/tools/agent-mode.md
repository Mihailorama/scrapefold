---
purpose: "How to use scrapefold from AI agents — machine-parseable output, fatal errors."
updated: "2026-05-25"
related:
  - ../../README.md
  - ../workflows/development.md
---

# Agent mode

scrapefold is built to be driven by AI agents (Claude Code, Codex, Cursor) as well as humans. Two interfaces:

1. **CLI** — `scrapefold` console script, Typer-based, `--json` flag everywhere.
2. **MCP server** — `scrapefold-mcp` console script, stdio transport by default.

## Ladder modes

For general pages set `ScrapeOptions(mode="quality")`, pass `--mode quality` to
`fetch` or `scrape`, or supply `mode` to the MCP `scrape_url` tool. An explicit
`engines` list takes precedence. Site-specific routes keep their specialized providers.

- `balanced` (default) chooses [fallbacks by failure](../architecture/overview.md#general-ladder-for-static_general).
- `quality` adds all remaining live general engines before Keenable.
- `fast` starts with Requests and Impersonate, then tries Exa, Jina and Keenable.
  After a certificate error the fallbacks are Selenium, Exa and Keenable.
- `free` skips paid engines and uses public Keenable and Jina even if keys are set.
- `copy_first` asks Exa and Keenable for indexed versions before contacting the site.

Each mode makes one paced Wayback attempt at the end if time remains.
Set `allow_archive=False` to disable it. DNS and confirmed missing pages retain
their stop rules. Explicit polite mode always starts with Requests.

Read `result.meta["content_source"]` for `live`, `index` or `archive`.
`max_copy_age_days` defaults to 365. Use `None` to accept any age. Undated copies
carry `copy_undated=True`. A publication date does not establish copy age.
[Keenable](https://docs.keenable.ai/api-reference/fetch-post) uses POST and
`usage.sku`. The keyless endpoint omits usage, so by default we request an
indexed copy only. Use `extra={"keenable_max_age_hours": 0}` for a live read
(the legacy `keenable_live=True` maps to zero). [Exa Contents](https://exa.ai/docs/reference/get-contents)
reports `crawled` for live reads and `cached` for indexed copies in `statuses`.
General routes request live Exa content with `exa_maxAgeHours=0`. Set this key
in `extra` to override it. Copy-first and copy-only reads default to indexed
content. Explicit engine lists retain provider defaults. On failure, `AllEnginesFailed.reason` and
`.message` summarize the outcome. Inspect `.attempts` for per-engine details.

## Batch fetches

Use `scrapefold batch urls.txt --concurrency 100 --mode balanced` with one URL
per line. Each completed URL emits one JSON line. Failed rows include
`url`, `error`, `reason` and `failures`. Every row carries
`requested_url`, since a page may land on another address. The command exits 1 after the last row
if any URL failed.

```python
from scrapefold import AllEnginesFailed, ScrapeOptions, scrape_many

async def read_pages(urls):
    async for outcome in scrape_many(
        urls, ScrapeOptions(mode="quality"), concurrency=100,
        limits={"browsers": 2, "firecrawl": 1, "jina": 4},
    ):
        if isinstance(outcome, AllEnginesFailed):
            print(outcome.url, outcome.reason, outcome.message)
        else:
            print(outcome.url, outcome.engine, outcome.meta["content_source"])
```

The iterator consumes URLs lazily, keeping at most `max(1000, 10 * concurrency)`
walks in flight. It yields in completion order and refills the window as you read.
Requests and Impersonate share the HTTP limit (`concurrency`). Local browsers
share three slots. Firecrawl gets two, Scrapingdog five, and other remote
providers ten each. Override a group with `limits={"http": 50, "browsers": 1}`
or use a provider name. Waiting for one provider leaves HTTP slots available.
A provider rate limit sends that page to the next engine immediately. The
batch skips that provider for Retry-After or 30 seconds if unspecified.
These cooldowns end with the batch. Existing provider pacing still applies.

## Fetch deadlines and body size

`timeout_s` bounds the entire async fetch, including redirects and body reads,
even for direct calls to `get_engine("requests")().scrape()`. Domain and provider
queue waits pause the timer. The router shares the time budget across engines.
The [general ladder](../architecture/overview.md#general-ladder-for-static_general)
caps each initial HTTP engine at eight seconds and later attempts at 25 seconds.
When Keenable is still ahead and available, live steps leave eight seconds
for that final copy. With explicit engines,
Requests leaves up to five seconds (at most half the remaining budget) for fallbacks.

Run `scrapefold doctor` for the general ladder's readiness and install commands.
Binary install commands assume you already downloaded the executable.
CloakBrowser uses `CLOAKBROWSER_LICENSE_KEY` or the login saved by `cloakbrowser login`.
The CLI and Python router load provider keys once per process from
`~/.config/scrapefold/env`, then `~/.config/enrichfold/env`. Environment variables win.
To disable paid providers, pass `extra={"policy": Policy(paid_allowed=False)}`
with `Policy` from `scrapefold`. Set `extra={"max_cost_usd": 0.01}` to cap
estimated spend per page.

Requests accepts up to 20 MiB of decoded page content by default. For example,
`ScrapeOptions(extra={"max_body_bytes": 1048576})` sets a 1 MiB cap. The engine
counts bytes after decompression, including when there is no `Content-Length`.
Exceeding the cap or deadline raises `EngineError` on direct calls. The router
records the failure and can try the next engine. Failed robots checks remain
final in polite mode.

## Polite Python fetches

Pass `ScrapeOptions(polite=True)` to `scrape()`, `crawl_site()` or
`get_engine("requests")().scrape()`. The default is off. With polite mode
enabled the router always tries Requests first, even if you omit it from
`engines`. Omit `engines` to continue through the default ladder.
Use `engines=("requests",)` to disable fallbacks.

```python
from scrapefold import AllEnginesFailed, RobotsDisallowed, ScrapeOptions, scrape

async def fetch(url):
    opts = ScrapeOptions(
        polite=True,
        engines=("lightpanda", "keenable", "jina"),
        extra={"jina_keyless": True},
    )
    try:
        return await scrape(url, opts)
    except RobotsDisallowed:
        return None
    except AllEnginesFailed as exc:
        if exc.target:
            print("Redirect requires a separate polite fetch", exc.target)
        for attempt in exc.attempts:
            print(attempt.engine, attempt.kind, attempt.status_code, attempt.message)
        raise
```

A denied or failed robots check stops the walk. After an allowed Requests
fetch fails or returns a suspicious page, the router tries the remaining
engines in order. Each local fallback takes a domain pacing slot. Only
Requests checks robots rules before each hop. Browser and remote readers control their own
navigation. Use Requests alone when every redirect needs advance approval.

Set `extra={"jina_keyless": True}` to omit the Authorization header for this
call, including when `JINA_API_KEY` or `JINAAI_API_KEY` is configured.

`ScrapeResult.attempts` and `AllEnginesFailed.attempts` contain ordered
`ScrapeAttempt` records for router decisions and engine calls, including a
successful final attempt. Each has `engine`, `kind`, `status_code` (when
known) and `message`. The existing `failures` strings remain available.
Direct engine calls have no router history.

A direct engine call raises `RedirectScopeViolation` with the same `.target`.
Both entry points raise `RobotsDisallowed` for a forbidden path. Crawls record
page failures in `CrawlResult.failures`.

Robots rules are cached per origin for 24 hours. An HTML response or a 4xx
other than 429 means no rules. A failed lookup, 429 or server error stops
the fetch. Checks use the request's user agent. The longest applicable delay
wins across the one-second minimum, Crawl-delay, site request rates and
adaptive backoff. Unsupported Request-rate windows stop the fetch.

Threads and event loops in one process share a queue per registrable domain.
By default, separate processes have independent queues. A 429 or 503 delays the next
request, honoring Retry-After in seconds or HTTP-date form. Queue time is
outside `timeout_s`. Polite crawls use this same queue for discovery and
pages, so enabling `autothrottle` as well adds no second delay.

### Sharing pacing and limiting waits

On Unix, point workers at the same local directory with `polite_state_dir`
or set `SCRAPEFOLD_POLITE_STATE_DIR` as a fallback. This requires
`fcntl.flock`. Each registrable domain has one locked JSON file with
`next_at` and `retry_at` as Unix timestamps. Workers share the deadlines
across restarts and keep their own robots caches.

```python
from scrapefold import PoliteWaitTooLong, ScrapeOptions, scrape

opts = ScrapeOptions(polite=True, polite_state_dir="./pacing", polite_max_wait_s=5)
try:
    result = await scrape(url, opts)
except PoliteWaitTooLong as exc:
    print(f"Wait {exc.wait_s:.1f}s or reschedule at Unix time {exc.retry_at}")
```

`polite_max_wait_s` defaults to `None` (unbounded). Use zero to reject any
known positive wait. Both direct Requests calls and `scrape()` raise
`PoliteWaitTooLong`, an `EngineError`, before a known delay exceeds the
limit. This checks each wait, including a FIFO estimate, crawl delay and
server cooldown. Network time and additional contention can extend the
total elapsed time. Both options require `polite=True`.

## Shared S3 page cache

Install `scrapefold[s3]` and configure credentials through the standard AWS
credential chain. Give the client list access to the index prefix and read
and write access to the index and pack objects.

```python
from scrapefold import ScrapeOptions, scrape

cache = {
    "bucket": "example-bucket",
    "endpoint_url": "https://storage.example",  # omit for AWS
    "prefix": "pages/",
    "index_refresh_s": 60,
    "index_dir": None,  # optional local directory for sidecars
    "max_age_s": None,
    "pack_size_bytes": 16 * 1024 * 1024,
    "flush_interval_s": 60,
    "shutdown_timeout_s": 3,
}
result = await scrape("https://example.org/page", ScrapeOptions(extra={"s3_cache": cache}))
```

Only `bucket` is required. The example shows the default thresholds.
A background thread starts at cache creation and refreshes the index every
`index_refresh_s` seconds. Set this to zero to request a refresh on each lookup.
The thread lists only `<prefix>/index/` and downloads up to four sidecars at
once. Lookups use the entries already loaded. A cold lookup can miss and
fetch the site while the index loads.

Set `index_dir` to a private local directory to reuse sidecars across restarts.
The thread loads local entries first, then downloads only unseen sidecars.
Local files contain URLs and are grouped by endpoint, bucket and prefix.

The newest fetch wins for the requested or final URL. A hit reads one gzip
member by byte range and retains the original engine, status and elapsed time.
Look for `result.meta["cached"]`, `result.meta["fetched_at"]` (Unix seconds)
and `result.meta["final_url"]`. Set `max_age_s` in seconds to limit reuse.
`None` accepts any age. Read errors log a warning and fall back to the router.

Use a separate prefix for each trust boundary. Keys ignore engines, headers,
cookies and output options. They lowercase the scheme and host, drop fragments
and retain queries. URLs and page contents can contain private data. Use
`skip_cache=True` to bypass reads and writes for sensitive requests.
The existing `cache_dir` disk cache is independent.

A background thread uploads accepted pages to `<prefix>/packs/` at the
compressed size or time threshold, then publishes the index. Visibility can
take a flush interval plus a refresh interval. Capacity and throttling errors
get up to ten attempts with exponential delays capped at 120 seconds. A full
queue drops new pages with a warning. Normal exit interrupts retry delays and
allows up to `shutdown_timeout_s` seconds for pending uploads across all packs
in the cache. Unfinished writes are logged and abandoned at the deadline.
A hard kill can lose pending pages.

## CLI subcommands

Install once with `uv tool install "scrapefold[firecrawl,apify,mcp]"`. Keys come from the
environment or `~/.config/scrapefold/env` (`chmod 600`, override `SCRAPEFOLD_ENV_FILE`).
The CLI fills missing keys from `~/.config/enrichfold/env` or `ENRICHFOLD_ENV_FILE`.
Both files refuse group or other permissions. The same rules apply to MCP.

```bash
scrapefold search "python" --engines exa,tavily --count 5 --json
scrapefold ask "Who created Python?" --engine perplexity --json
scrapefold places "cafe" --lat 52.52 --lng 13.405 --radius-m 500 --provider scrapingdog --json
```

Search returns `query` and `results`. Ask returns `engine`, `model`, `answer` and
`citations`. The legacy `enrichfold search` and `enrichfold ask` commands keep
their flags and JSON output. Places returns `places`, `requests` and `truncated`.
Choose `scrapingdog` or `serpapi` and cap usage with `--max-requests` (default 1).

Both CLIs support [`email find` and `email verify`](../enrichfold/emails.md).
Use `--json` for the address, verdict, source and attempt costs. Only pass
`--allow-paid` when the caller authorizes spending provider credits.

### Firecrawl page monitors

Set `FIRECRAWL_API_KEY` in the environment or private file described above.
The base installation supports [Firecrawl v2 monitors](https://docs.firecrawl.dev/features/monitoring).
Creating one schedules recurring checks that can spend credits.

Choose one creation method. With no flags other than `--json`, create reads
a JSON object from stdin. Use `--file monitor.json` for the same body on disk.
The flags below create one scrape target per URL.

```sh
scrapefold monitor create --name Example --schedule daily --goal "Track headline changes" \
  --url https://example.org/blog --url https://example.org/news --retention-days 90 --json
```

Equivalent stdin request

```sh
scrapefold monitor create --json <<'JSON'
{
  "name": "Example",
  "schedule": {"text": "daily"},
  "goal": "Track headline changes",
  "targets": [
    {"type": "scrape", "urls": ["https://example.org/blog"]},
    {"type": "scrape", "urls": ["https://example.org/news"]}
  ],
  "retentionDays": 90
}
JSON
```

Use the creation response’s `data.id` as `MONITOR_ID` and a completed
check’s `data[].id` as `CHECK_ID`. Delete only the monitor you want to stop.

```sh
scrapefold monitor list --json
scrapefold monitor checks "$MONITOR_ID" --limit 5 --status completed --json
scrapefold monitor check "$MONITOR_ID" "$CHECK_ID" --limit 50 --json
scrapefold monitor delete "$MONITOR_ID" --json
```

Each command returns one provider response with `engine` set to `firecrawl`.
The detail response keeps `data.pages`, including diffs and judgments, and
any pagination links. Limits range from 1 to 100. On `checks`, status filters
checks. On `check`, it filters pages, for example `--status changed`.
Request failures exit 1 with a reason on stderr and a JSON `error` on stdout
when `--json` is set.

### `scrapefold actor ...` (Apify)

`search "<query>"`, `info <actor>` (input schema), `run <actor> --input '<json>' --wait N`
(returns `run_id`, `status`, `dataset_id`), `status <runId>`, `items <datasetId|runId> --limit N`.
All take `--json`. Token: `APIFY_TOKEN` or `APIFY_API_TOKEN`.

### `scrapefold fetch <url>` / `scrapefold scrape <url>`

`fetch` is the same command under the name agents look for. `--provider` is an alias of
`--engines`. Scrape a single URL and print its markdown (or JSON with `--json`).

```bash
# Print markdown to stdout
scrapefold scrape https://example.com

# Machine-parseable JSON
scrapefold scrape https://example.com --json | jq '.markdown'

# Force specific engine(s)
scrapefold scrape https://example.com --engines jina,firecrawl

# Write markdown to file
scrapefold scrape https://example.com --output page.md
```

JSON output shape: `ScrapeResult` as dict — `url`, `text`, `markdown`, `html`, `engine`, `elapsed_ms`, `cost_usd`, `json`, `screenshot_b64`, `meta`, `failures`.

### `scrapefold crawl <url>`

Crawl a site (BFS up to `--max-pages`) and optionally write a stitched markdown file.

```bash
# Stitched output to file
scrapefold crawl https://docs.example.com --output site.md --max-pages 50

# Per-page .md files in a directory (one file per crawled URL)
scrapefold crawl https://docs.example.com --per-page-dir ./pages/

# Both: stitched file + per-page dir
scrapefold crawl https://docs.example.com --output site.md --per-page-dir ./pages/

# JSON summary
scrapefold crawl https://docs.example.com --output site.md --json
```

`--per-page-dir DIR`: writes `<sha256(url)[:16]>.md` for each page; prints one `wrote <path> (<url>)` line to stderr per file. Designed for feeding per-URL markdown into downstream parsers.

### `scrapefold list-engines`

Print every engine registered in the lazy registry.

```bash
scrapefold list-engines
scrapefold list-engines --json | jq '.[]'
```

### `scrapefold classify <url>`

Print the `SiteClass` the router would assign to a URL.

```bash
scrapefold classify https://www.linkedin.com/in/someone
# → linkedin_profile

scrapefold classify https://www.linkedin.com/in/someone --json
# → {"url": "...", "site_class": "linkedin_profile"}
```

### `scrapefold doctor`

Post-install health check — version, Python, MCP extra presence, and
per-engine availability (which optional extras are importable):

```bash
scrapefold doctor            # human-readable
scrapefold doctor --json     # {"version": ..., "mcp_extra": true, "engines": {...}}
```

### `scrapefold update`

Self-update via the running interpreter's pip:

```bash
scrapefold update --check           # compare installed vs latest on PyPI
scrapefold update --check --json    # {"current": ..., "latest": ..., "update_available": ...}
scrapefold update                   # pip install --upgrade scrapefold
scrapefold update --extras mcp      # upgrade as scrapefold[mcp]
```

### `scrapefold install [client]`

One-click MCP registration — see [MCP server → One-click registration](#one-click-registration) below.

```bash
scrapefold install claude          # register in Claude Code
scrapefold install --json          # print mcpServers config JSON
```

## CLI agent flags

| Flag | Behavior |
|---|---|
| `--json` | Output is a single JSON document on stdout, no ANSI colors, no spinners |
| `--engines` | Comma-separated engine override for `scrape` (e.g. `jina,firecrawl`) |
| `--output PATH` | Write markdown / stitched crawl file to disk instead of stdout |
| `--per-page-dir DIR` | (`crawl` only) Write one `.md` per crawled page; path = `sha256(url)[:16].md` |
| `--max-pages N` | (`crawl` only) Page limit, default 100 |
| (default) | Errors are fatal — non-zero exit code + clear message to stderr |

Examples:

```bash
scrapefold scrape https://example.com --engines requests --json | jq '.text'
scrapefold list-engines --json
```

Exit codes:

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | All engines in chain failed |
| 2 | Invalid options or unknown engine |
| 3 | Cache / IO error |

## MCP server

`scrapefold-mcp` is a stdio MCP server built on the official `mcp` SDK
(FastMCP). Without the `mcp` extra installed it exits with code 2 and an
install hint.

```bash
pip install "scrapefold[mcp]"
scrapefold-mcp                          # stdio transport
```

### One-click registration

`scrapefold install <client>` registers the server for you:

```bash
scrapefold install claude    # runs: claude mcp add scrapefold -- scrapefold-mcp
scrapefold install codex     # runs: codex mcp add scrapefold -- scrapefold-mcp
scrapefold install cursor    # merges ~/.cursor/mcp.json in place
scrapefold install vscode    # runs: code --add-mcp '{"name":"scrapefold",...}'
scrapefold install generic   # prints the mcpServers JSON for any client
scrapefold install --json    # emits the config JSON alone (machine-parseable)
scrapefold install claude --print-only   # show the command without executing
```

If the client's own CLI (`claude` / `codex` / `code`) is not on PATH, the
command to run is printed instead of executed — nothing fails silently.

### Agent setup prompt

Agents can self-install from a single fetchable instruction page:

```
fetch https://scrapefold.com/install.md
```

(Source: [docs/install.md](../install.md), served raw via GitHub Pages —
`docs/.nojekyll` keeps `.md` files unprocessed. `https://scrapefold.com/llms.txt`
indexes it for LLM crawlers.)

### Manual configuration

Drop this into `~/.claude/mcp.json` or a project-local `.mcp.json`:

```json
{
  "mcpServers": {
    "scrapefold": {
      "command": "scrapefold-mcp",
      "args": [],
      "env": {
        "FIRECRAWL_API_KEY": "fc-...",
        "BRIGHTDATA_API_KEY": "..."
      }
    }
  }
}
```

Exposed tools:

| Tool | Args | Returns |
|---|---|---|
| `scrape_url` | `url`, `engines?` (comma-separated), `render_js?`, `stealth?`, `focus?` | `ScrapeResult` JSON (screenshot dropped, oversized `html` nulled). With `focus="query"`, only BM25-relevant markdown blocks are returned — a fraction of the tokens of the full page |
| `crawl_site` | `url`, `max_pages?` (default 25) | `{url, pages, markdown, failures}` — `markdown` is the stitched crawl |
| `list_engines` | — | fetch engine name list |
| `search` | `query`, `engines?`, `count?`, `country?`, `language?` | Merged ranked hits |
| `ask` | `query`, `engine?`, `model?` | Answer and citations |
| `classify_url` | `url` | `{url, site_class}` |

Error honesty: when every engine fails, `scrape_url` returns a structured
`{"url", "error": "all engines failed", "failures": [...]}` — never an
error page posing as content. (The router itself never returns a
suspicious/blocked page: it escalates, and raises when the ladder is
exhausted.)

The six tool definitions and instructions have a tested budget of 1,200 estimated tokens.

Planned (not yet implemented): `inspect_options` tool, `scrapefold://cache/{sha}`
and `scrapefold://engines` resources.

## Why no `--dry-run` flag

scrapefold has no side effects on the local system other than writing cache files and (for `crawl`) an output markdown file. There's nothing to "simulate" — pass `--cache-dir /tmp/x` and `--output /dev/null` if you need a no-trace run.
