# Optional local browsers

SCRAPEFOLD-95 · Linux x86-64 · 2026-12-28

All four engines are available by name. [Installation and host setting](../README.md#optional-local-browsers)
covers `SCRAPEFOLD_EXTRA_ENGINES` and Fortress production conditions.
`scrapefold doctor` checks the optional packages or the Moli executable without
starting a browser. An installed SDK can still need its initial browser download.

## Release checks and routing decisions

- [Clearcote](https://github.com/clearcotelabs/clearcote-browser) uses the
  [BSD-3-Clause](https://github.com/clearcotelabs/clearcote-browser/blob/main/LICENSE)
  open build without registration. SDK 0.83.0 drove [Chromium 158.0.8127.107](https://github.com/clearcotelabs/clearcote-browser/releases/tag/v0.1.0-pre.27)
  via `CLEARCOTE_BINARY`. The archive matched SHA-256 and the signed checksum
  verified against the [pinned signing key](https://github.com/clearcotelabs/clearcote-browser/blob/main/docs/VERIFY.md).
  Its only pass was also a Camoufox pass.
- [ShardBrowser](https://github.com/ProxyShard/ShardBrowser#licensing) has an MIT
  launcher. The closed engine permits scraping but restricts commercial browser,
  anti-detect and fingerprint-spoofing products. The vendor asks for contact
  before building a commercial product on it. [ShardX](https://github.com/ProxyShard/ShardBrowser/tree/main/sdks/python)
  2.1.9 installed Chromium 159.0.8154.58. Its archive ETag matched the
  [vendor manifest](https://github.com/ProxyShard/ShardBrowser/blob/main/runtime.json).
  No independent checksum or signature was published there for the Linux
  engine. An ETag is only a version check. It added no passes.
- [Moli](https://github.com/lexmount/moli) runs without registration under
  [MIT or Apache-2.0](https://github.com/lexmount/moli/blob/main/Cargo.toml).
  The [v1.1.37](https://github.com/lexmount/moli/releases/tag/v1.1.37) Linux
  archive matched GitHub's SHA-256. It passed none of the six pages.
  The adapter uses `moli fetch --dump json` for rendered HTML, status and
  redirects. It accepts wait options and keeps cookies and headers off the command line.
- [Fortress](https://github.com/tiliondev/fortress) always requires an explicit
  choice. [Licence 1.1](https://github.com/tiliondev/fortress/blob/main/LICENSE)
  §1.1 makes use acceptance, §2.3 limits unregistered use to the first-generation
  engine, and §3 conditions production use. This check permitted no acceptance,
  sign-in or key. The [v153 release](https://github.com/tiliondev/fortress/releases/tag/v153.0.8010.36)
  publishes SHA256SUMS. No Fortress build was installed or run. Only the adapter
  was tested with a mock.

Clearcote, ShardBrowser and Moli each returned HTTP 200, HTML, text and Markdown
on both `https://example.com` (“Example Domain”) and
`https://quotes.toscrape.com/js/` (“Albert Einstein” in the rendered quotes).
ShardBrowser rejects default viewport and media overrides, so the adapter
connects to its own temporary profile with Patchright's `no_defaults=True`.

## One-run screen

Six entries from [bench_antibot.py](../scripts/bench_antibot.py), one engine
and one page at a time. Each engine ran in a separate Python process with
`wait_ms=1000` and `timeout_s=50`. The script's `one` function checked for its
expected phrase in returned Markdown or text. A miss includes router rejection
or a fetch error. These are screening results on a loaded host, with no retries
or CAPTCHA solving. They do not predict general success rates.

Each page cell shows the result and elapsed seconds. The totals cover all six attempts.

| Page | Camoufox | Patchright | Clearcote | ShardBrowser | Moli |
|---|---:|---:|---:|---:|---:|
| Stack Overflow, sorted array | miss 39.84 | miss 11.97 | miss 38.29 | miss 9.97 | miss 4.35 |
| npm, React | miss 20.14 | miss 11.73 | miss 23.58 | miss 9.39 | miss 9.28 |
| eBay, LEGO | miss 25.32 | miss 11.14 | miss 28.50 | miss 11.12 | miss 3.12 |
| New York Times, technology | pass 20.88 | miss 14.40 | pass 22.72 | pass 26.96 | miss 4.02 |
| IMDb, Shawshank | miss 13.10 | miss 6.15 | miss 36.91 | miss 10.17 | miss 3.62 |
| JSTOR, computer science | miss 13.21 | miss 7.78 | miss 27.64 | miss 38.48 | miss 2.67 |
| Passes | 1/6 | 0/6 | 1/6 | 1/6 | 0/6 |
| Total seconds | 132.49 | 63.17 | 177.64 | 106.09 | 27.06 |
| Estimated peak MiB | 778 | 3189 | 328 | 3362 | 184 |

The script's `peak_mb()` sums the Python and child high-water marks. Peaks may
occur at different times, and this measure misses concurrent child memory.
Camoufox 0.5.11 installed its official Camoucat 159.0-beta.48 build with SDK
SHA-256 verification. Patchright 1.64.4 ran as a temporary single-engine
adapter with its official Chrome Headless Shell 156.0.8078.4 archive checked
against the download server's MD5. Patchright is not a registry entry.
