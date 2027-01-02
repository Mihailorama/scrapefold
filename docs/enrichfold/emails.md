# Find and verify a work email

Use the same commands with either `scrapefold` or `enrichfold`.

```bash
scrapefold email find --first Jane --last Doe --domain example.com --json
scrapefold email verify jane.doe@example.com --json
```

In an async Python function, pass the address you actually found to the verifier.

```python
from scrapefold import find_email, verify_email

found = await find_email(first_name="Jane", last_name="Doe", domain="example.com")
if found.value:
    check = await verify_email(found.value)
    print(check.status, check.provider, check.attempts)
```

By default, finding starts with `site_contacts`. It only accepts an address
printed on the company site at the requested domain with both names separated
by a dot, hyphen or underscore, in either order. The page URL is the source.
Publication alone leaves the status `unknown`. Verification skips the site.

The remaining providers run in the order below, with confirmed free lookups
first. To restrict or reorder them in Python, pass e.g.
`providers=["site", "hunter"]`. The site always goes first when included.
The first matching address ends the search. So does the first verification
verdict of `valid`, `invalid` or `catch_all`. An `unknown` verdict moves on to
the next provider and is returned only if none settles it. Only a positive
mailbox verdict without a catch-all indication yields `valid`.

## Credits and settings

Set credentials in the environment or the [private settings files](../tools/agent-mode.md#cli-subcommands).
The library checks account balances on each run. A paid plan or uncertain
free balance requires `allow_paid=True` or `--allow-paid`. This can spend
credits at several providers if earlier lookups miss or fail. An exhausted
balance skips the lookup. Concurrent users can change balances between checks.

Free allowances checked on 2027-01-02.

- **Hunter** (`hunter`, `HUNTER_API_KEY`) offers [50 credits per month](https://help.hunter.io/en/articles/11131690-pricing-plans-and-feature-faqs).
  The [API](https://hunter.io/api-documentation/v2) reports shared credits or
  separate search and verification quotas. A shared credit covers one search
  or two verifications. The finder uses `email-finder/found` to exclude inferred
  addresses. The free check also accounts for [paid packs retained after a downgrade](https://help.hunter.io/en/articles/11738860-credit-packs-how-to-buy-extra-credits-in-hunter).
- **Snov.io** (`snov`, `SNOV_CLIENT_ID` and `SNOV_CLIENT_SECRET`) lists
  [50 free credits per 30 days](https://snov.io/knowledgebase/what-is-a-credit/).
  Its [API reference](https://snov.io/api) describes requesting test access,
  while the [credentials guide](https://snov.io/knowledgebase/how-to-get-api-credentials/)
  lists API access on Trial. The balance reports total credits only, so both
  finding and [verification](https://snov.io/knowledgebase/email-verification-credits/) require paid opt-in.
- **ZeroBounce** (`zerobounce`, `ZEROBOUNCE_API_KEY`) supports
  [verification only](https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-validate-emails)
  here. It advertises [100 free monthly credits](https://www.zerobounce.net/free-email-verifier).
  The [balance endpoint](https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-credit-balance)
  combines free and purchased credits, so verification requires paid opt-in.
- **LeadOcean** (`leadocean`, `LEADOCEAN_API_KEY`) includes
  [1,000 free records once](https://leadocean.io/docs/limits).
  Finding needs room for two records, one for a single profile search by name
  and domain and one to reveal the work email after an exact name match.
  Checking an address uses one record and returns the status on the matching
  work email from [person enrichment](people-search.md#leadocean).

## Reading the result

`value` is the matching address. `provider` identifies its source.
Both are null when no provider returns a match. `source_url` and `confidence`
are null when absent. Hunter scores stay on their original 0–100 scale.

`attempts` records each provider's outcome and cost. Missing credentials give
`unavailable`. Skips show `quota_exhausted`, `quota_unknown` or `paid_only`.
A lookup records `hit`, `miss` or `error`. A `hit` means a result was returned,
including an invalid verdict. The `cost` field marks free or potentially paid
use. `credits` gives provider units from the receipt or documented charge,
zero for skips and null when the charge is unknown.

A miss or a run with only skipped providers exits successfully with a null
value. If a provider fails and no later lookup succeeds, the CLI exits with
code 1 and includes an `error` field alongside the attempts in JSON.
