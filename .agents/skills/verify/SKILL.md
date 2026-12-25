---
name: verify
description: Check a change in scrapefold (fetch/search CLI, MCP server, engines, ladders) end to end before calling it done - run lint, types and the tests of changed files, fetch real public pages through the CLI, try to break it, report what ran. Use after any code change in this repo, before opening or merging a PR, and when asked to verify, check or test a change.
---

# Verify a change in scrapefold

Done means every step below ran on this change and the report lists its output. A step that cannot run goes in
the report with its error (last 30 lines). Nothing is skipped silently.

Use only public test pages (example.com, httpbin.org, toscrape.com, scrapingcourse.com) and the read-only
commands below. Never bypass a captcha or a login wall. Report it as a result. Paid engines cost money, so use one
call per changed engine at most. Standard: shipitfold `standards/verify/README.md` (Plane SDLC-86).

## 1. Build

The devserver CPU is shared. Lint, type-check and test only the changed files, under `nice -n 10`. The full suite
runs in CI. Work in a worktree with its own venv. When the root project pins an enrichfold version that is not on
PyPI yet, `uv run` cannot resolve it, so install the way CI does:

```bash
uv venv ../verify-venv && VIRTUAL_ENV=../verify-venv uv pip install -e ./packages/enrichfold -e ".[firecrawl,impersonate,test,mcp]"
export PATH=$PWD/../verify-venv/bin:$PATH
nice -n 10 ruff check <changed .py files>
nice -n 10 mypy <changed src files>
nice -n 10 python -m pytest -q -m "not paid and not network" <tests of the changed modules>
```

Correct result: `No issues found` from ruff and mypy, and `N passed` from pytest.

## 2. Start

scrapefold is a CLI and an MCP server. There is nothing to deploy. Keys come from the environment first, then
`~/.config/scrapefold/env`, and the CLI reads that file by itself.

- Up when `scrapefold --help` lists the commands and `scrapefold doctor` shows the engines you need as available.
- MCP up when this prints the tool list (`scrape_url`, `crawl_site`, `list_engines`, `classify_url`, `search`, `ask`):

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"verify","version":"0"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | timeout 30 scrapefold mcp
```

## 3. Use it like a user

| Area | Do | Correct result |
|---|---|---|
| Fetch, default ladder | `scrapefold fetch https://example.com --json` | exit 0, `engine` `requests`, markdown starts with `Example Domain`, `failures` empty |
| A changed engine | `scrapefold fetch https://example.com --engines <engine> --json` | `engine` is that engine, markdown is not empty. One paid call at most |
| Routing (`ladders.py`, `router.py`) | `scrapefold classify <url>` | the site class you expect, e.g. `classifieds` for avito.ru |
| Search (enrichfold) | `enrichfold search "<query>" --json` | `{query, results: [{engine, engines, title, url, snippet, score}]}`. This shape is a contract (see AGENTS.md) |
| Monitor | `scrapefold monitor list --json` | provider JSON plus `"engine": "firecrawl"`. Read-only, so it does not create monitors |
| MCP | the handshake in step 2, then a `tools/call` of the changed tool | a result, not a JSON-RPC error |

## 4. Try to break it

Each line ran on 2026-12-25 with the result shown.

- **A page that only renders in JS:** `scrapefold fetch https://quotes.toscrape.com/js/ --json`. The ladder escalates,
  failures show `requests:suspicious` and `impersonate:suspicious`, and the `lightpanda` browser returns the quotes.
- **403:** `scrapefold fetch https://httpbin.org/status/403 --engines requests,impersonate --json`. Exit 1, stdout
  empty, stderr `all engines failed ... ['requests:empty', 'impersonate:empty']`.
- **Captcha or challenge page:** `scrapefold fetch https://www.scrapingcourse.com/cloudflare-challenge --engines requests,impersonate --json`.
  Exit 1, both engines `suspicious`. Report it. Never add a bypass to get a pass.
- **Redirect loop:** `scrapefold fetch https://httpbin.org/redirect/40 --engines requests --json`. Exit 1 within
  seconds, stderr `Exceeded maximum allowed redirects`.
- **Huge page:** `scrapefold fetch https://en.wikipedia.org/wiki/List_of_sovereign_states --engines requests --json`.
  Exit 0, about 270 KB of markdown in about 9 s, no crash.
- **Vendor failure and fallback:** `FLOWDA_API_KEY=bad-key scrapefold fetch https://example.com --engines flowda,requests --json`.
  Exit 0, `engine` `requests`, failures `flowda:error:HTTP 401 ...`. Run the same check for the vendor you changed.
- **The vendor changed its API:** run one real call of the changed engine. Offline fixtures do not catch this. On
  2026-12-24 every Flowda call returned 400 for weeks while the tests stayed green.
- **Parallel load:** for a bench or a batch, use `scripts/bench_antibot.py --workers 2`. Vendor rate limits
  (Firecrawl, Flowda 429) look like failures and are not real blocks.
- **Contracts:** `--json` shapes of `fetch`, `search` and `ask`, and exit code 1 with the reason on stderr. Callers
  in Node and in skills parse these.

## 5. Report

Put this in the PR body:

```
Verified: <step> - <command> -> <key output line>
Not verified: <step> - <why>
Broken: <what failed, how to reproduce>
```
