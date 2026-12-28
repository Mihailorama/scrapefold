# Comparing scraping engines (SCRAPEFOLD-96)

We maintain Scrapefold, the wrapper under test. We choose its adapter defaults, detection rules
and corpus. Those choices can favor some engines. A comparison measures these integrations
on a particular network and date. It cannot establish the best provider or the performance
of a vendor's other plans, native SDK or custom configuration.

## Page set and scoring

The ordered `SITES` in [bench_antibot.py](../../scripts/bench_antibot.py) contains 61 public
pages in 10 protection groups, including the mixed in-house group. URLs and phrases come from
[Belluxx/sharp-search](https://github.com/Belluxx/sharp-search) (MIT). Labels are historical.
Sites change vendors, content, languages and access policies. Check the phrases and freeze
the revision before comparing. The first five pages are a plumbing check from one group.

An attempt opens a page when it returns nonblank text or Markdown, passes Scrapefold's
`is_empty`, `target_warning` and `detection.is_suspicious` checks, and contains the public
phrase in text or Markdown, ignoring case. The checks reject known blocks, error statuses
and script shells. Phrases can occur in navigation or disappear from legitimate pages.
Record whether engines can return cached or indexed copies. A match cannot establish freshness.

For a **private** file, use one authorized HTTP(S) URL per line without credentials or phrases.
Apply the same checks except the phrase. An unexpected redirect, login form, unrelated content
or unfamiliar challenge can pass. A valid terse page can fail. The score measures apparent
readability only. Keep the input, raw rows and logs private. Even an ordinal or corpus hash
can identify a known list. Selected remote engines receive the URLs.

## Reproduce

Use a POSIX host, Python 3.11+ and the repository's [development setup](../workflows/development.md).
Install the selected extras and required browsers first. Record the commit, Python, OS, CPU,
browser builds, region, network, plan, limits and run window separately. Keep these fixed.
Check terms, permissions and budget before using providers. These examples select local HTTP
engines only. Run one comparison at a time.

```sh
umask 077
mkdir -p .work
python -m pip install -e ./packages/enrichfold -e '.[impersonate]'
python scripts/bench_antibot.py compare --engines requests,impersonate --limit 5 --runs 3 --seed 96 --workers 4 --out .work/smoke4.jsonl
python scripts/bench_antibot.py summary .work/smoke4.jsonl --out .work/smoke4
python scripts/bench_antibot.py estimate .work/smoke4.jsonl
```

For the full set omit `--limit` and choose a fresh JSONL path. For a private comparison add
`--private .work/urls.txt`, omit the limit and use separate paths for raw data and summaries.
Without a subcommand the script still runs the original ladder benchmark.

Each run assigns a seeded permutation of engines to every page. The driver starts each
page's first engine in file order, then each page's second engine, and so on. It waits
for the next scheduled start if its site or worker is busy. The JSONL records the seeded
`position` and start date. A single writer appends rows as attempts finish.

`--workers` defaults to four concurrent attempts that need no local browser. Local browser
engines share one additional slot. No two attempts may run at the same time against the
same registrable domain (hostname fallback), even across subdomains or engine types.
Timings are measured under this concurrency and include contention for system resources.
Keep the worker count fixed when comparing or resuming runs.

Each attempt starts a fresh process and calls the adapter directly with the same
120 s timeout, cache bypass, link extraction off and no solver key. No ladder fallback occurs.
Adapters may perform internal retries, ignore options or use provider caches.
Policy exclusions (including paid government routes) get a row
without a request. Unavailable engines stop setup. Keep the same seed, engine order, versions,
run count (at least three), input and code on restart. Repeat the identical command. The
driver locks the output, skips finished run/page/engine keys and regenerates the same order.
An interrupted in-flight call may be charged again. Keep one raw file per experiment.

## Reading the reports

`summary` requires a complete matrix. It writes Markdown and JSON. Provider throttling is
non-comparable. A target HTTP 429 counts as a block. Some adapters lose status provenance,
so check ambiguous throttles before interpreting a run.

First count the distinct pages on which each engine hit its provider limit at least once.
If the count exceeds 10% of all input pages, list that engine separately under **Not
Comparable** with its affected page count (`provider_rate_limit_pages`). Exactly 10% stays
eligible. Policy skips never count toward this threshold. Next, drop a page from the paired
comparison if any remaining engine has a provider limit or policy skip there. **Coverage**
reports the number of distinct pages dropped. Only retained engines contribute to scores,
protection groups and unique wins. Private reports suppress small exclusion and coverage
cells under the same ten-site rule as the scores.

- Each page gets one vote. A strict majority of its attempts must open it. Ties fail.
  Report a 95% Wilson interval over pages, including failures. Repeated attempts are
  correlated. The interval describes sampling uncertainty under independent pages and
  does not correct for this convenience sample, common infrastructure or network drift.
- Protection rows use the same rule within each group. Unique pages pass for exactly one
  engine by that rule. A competitor may have succeeded intermittently.
- Median and nearest-rank p90 seconds cover all comparable attempts, including failures.
  The timer excludes worker startup. Peak MiB is the maximum worker RSS high-water mark
  plus the largest waited-for child peak for that attempt. Peaks can occur at different
  times and simultaneous browser children can be missed. Remote memory is unavailable.
- USD per open divides the cost of all comparable attempts by successful attempts, including
  the cost of misses in the numerator. The raw USD field uses a nonzero adapter estimate
  when available, otherwise the registry rate. Keenable and Treg return their own usage
  costs. Unknown prices and undefined ratios are null.
  These are planning estimates. Failure billing, credits, tiers and retries can vary.
- Private output contains only counts and percentages by registered engine name. Group
  URLs by registrable domain (hostname fallback), pool votes within a site, then count
  each site once. Suppress the whole row below ten sites or when either nonempty outcome
  has fewer than ten sites, so subtraction cannot recover a small cell. Avoid publishing
  overlapping subsets that could be differenced.

`estimate` replays the seeded start order with the calibration run count, worker count,
site locks and single local browser slot. It uses mean wall time per attempt including
startup, accounting for public policy exclusions and assuming 1,000 distinct eligible
private sites. By default it projects each registry entry separately. To estimate one
joint run, supply the selection, for example `estimate .work/smoke4.jsonl --engines
requests,impersonate,scrapling_fast`. This calculation makes no requests.

For joint estimates only, engines listed in `unmeasured` use the pooled mean for their
worker type. Without a sample for that type the time is null. Unknown prices make total
USD null and appear in `unpriced`. The subtotal `known_usd` excludes compute and unknown
charges. A small calibration cannot predict private site complexity, provider latency,
throttling or network changes.

## Production ladder

```sh
python scripts/bench_antibot.py production .work/batch.jsonl
```

Feed `ladder_stats` the JSONL emitted by `scrapefold batch`, including failures. It counts
opened pages, winners, failure reasons and attempt kinds (including skips and retries).
Current failed rows have only `reason` and `failures`, so their engine-prefixed entries
supply fallback kinds. Time and USD cover the returned winning results only. The batch
format omits per-attempt timings and costs and failed-walk totals. Check coverage counts.
This describes traffic and routing. Earlier engines get first choice, later engines see
only earlier misses, and the walk stops on success. Winner shares cannot rank engines.
