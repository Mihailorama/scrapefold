# Anti-bot bench results

See the [benchmark method](benchmark-method.md) for the separate head-to-head protocol.

The bench is `scripts/bench_antibot.py`: 61 pages in 10 protection groups. A page
passes only if its text contains a phrase from the real page, which a block page lacks. Sites
also judge the IP address, so scores move between networks and runs.

## Free engines, 2027-01-01 (SCRAPEFOLD-96)

Eight free engines, three runs each: [results](https://scrapefold.com/free-web-scrapers/) and
[raw rows](https://github.com/Mihailorama/scrapefold/releases/download/bench-2027-01-01/free-engines-2027-01-01.jsonl).
`impersonate` and `pydoll` opened 33 pages each and 40 together, the same set as all eight.

## Flowda, 2026-12-24 (SCRAPEFOLD-81)

Run on the devserver against main with PR #60 merged, `--engines flowda --workers 2`, three runs back to back.
Earlier the same day every call had failed with `400 code=16002`, because Flowda had renamed the
`html` format to `raw_html`. PR #60 fixed that.

| Engine | Runs | Passed | Median fetch |
|---|---|---|---|
| Flowda | 3 | 34, 39, 40 of 61 (33 every run, 40 at least once) | 5.0 s, 2.3 s, 2.8 s |
| Free ladder (`requests,impersonate`) | 1 | 29 of 61 | 1.5 s |
| Firecrawl | 1 | 10 of 61, not comparable: 50 calls hit Firecrawl's own rate limit | 4.8 s |

Flowda loaded 16 pages that the free ladder missed. The free ladder loaded 5 pages that Flowda never did.
The probe call cost 1 Flowda credit per page.

Pages passed by Flowda in every run or at least once, by system:

| System | Pages | Flowda every run | Flowda at least once | Free ladder |
|---|---|---|---|---|
| Cloudflare | 16 | 7 | 9 | 3 |
| Akamai | 8 | 6 | 7 | 5 |
| DataDome | 11 | 2 | 2 | 4 |
| PerimeterX | 6 | 5 | 6 | 5 |
| Kasada | 3 | 2 | 3 | 1 |
| AWS WAF | 3 | 3 | 3 | 3 |
| Imperva | 2 | 0 | 0 | 0 |
| Anubis | 3 | 3 | 3 | 3 |
| Fastly | 1 | 0 | 0 | 0 |
| In-house | 8 | 5 | 7 | 5 |

Flowda failed every run on these pages:

- **Empty content:** economist.com, trovaprezzi.it, researchgate.net, etsy.com, tripadvisor.com, yelp.com, reuters.com, g2.com, leroymerlin.it, immobiliare.it, pokemoncenter.com, coles.com.au and expedia.com. In each case the call succeeded, but the text came back empty or too short to contain the phrase.
- **Block page returned as content** (flagged by scrapefold detection): npmjs.com, scrapingcourse.com (Cloudflare challenge) and jstor.org (Fastly).
- **Mixed failures:** glassdoor.com, quora.com (a sign-in wall), nytimes.com and thefork.com. These came back empty, as a block page, or hit the 60 s timeout.
- sec.gov was not sent to Flowda at all. Scrapefold keeps paid engines off that route.

DataDome is the main gap: 2 of 11 pages.

Each failure category and per-site reason is in `scripts/bench_antibot.py --out` JSON.
The raw run files are not kept in git.
