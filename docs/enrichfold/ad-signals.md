# Ad signals and Russian company cards

Enrichfold 0.15.2 adds these providers (SCRAPEFOLD-72). Search a domain or
keyword, inspect the creative, and resolve the advertiser only when its legal
marking identifies it. A domain alone cannot establish the advertiser's INN.

| Source | Lookup | Access |
|---|---|---|
| [Adyntel](https://docs.adyntel.com/ad-libraries) | Domain on LinkedIn, Google, Meta and TikTok. Keywords on [Meta](https://docs.adyntel.com/ad-libraries/meta-ad-search) and [LinkedIn](https://docs.adyntel.com/ad-libraries/linkedin-keyword-search). | Account with credits, `ADYNTEL_EMAIL` and `ADYNTEL_API_KEY` |
| [Keys.so](https://apidoc.keys.so/) | Yandex Direct and RSYA creatives, domain budget estimates, organic positions and an existing AI tracker project | Account with API access and `KEYSSO_TOKEN` |
| [Yandex marking](https://yandex.ru/support/direct/ru/messengers-ads/features-views) | Extract an INN from the advertiser disclosure text or the RSYA `legal` field | Local parsing, no account |
| [EGRUL](https://egrul.nalog.ru/) | First lookup by exact INN for name, INN and OGRN | Free public search |
| [Rusprofile](https://www.rusprofile.ru/sources) | Public company page including visible OKVED, director, headcount and revenue | No account for the public adapter. Masked fields stay missing. |
| [Kontur.Focus](https://focus.kontur.ru/site/api) | API 3.0 `req` for missing registration details or director | Optional API subscription and `KONTUR_FOCUS_API_KEY` |

Each setting comes from the process environment first. Missing values fall
back to `~/.config/scrapefold/env`, then `~/.config/enrichfold/env`. Override
these paths with `SCRAPEFOLD_ENV_FILE` or `ENRICHFOLD_ENV_FILE`. Use
`NAME=value` lines and mode `0600`. Files accessible to group or others
are ignored. The adapters do not export file credentials into the process.

## From a keyword or domain to an advertiser and company card

The example uses a synthetic query. Calling it uses one Keys.so report page.
Each unique marked advertiser triggers a public lookup and potentially a
billable Kontur call if configured. Limit the number of lookups explicitly.

```python
from enrichfold import KeysSoProvider, company_card

async def advertisers(*, keyword=None, domain=None, limit=3):
    ads = await KeysSoProvider("rsya").ads(keyword=keyword, domain=domain)
    cards = {}
    for ad in ads:
        inn = ad["advertiser_inn"]
        if not inn or inn in cards:
            continue
        if len(cards) >= limit:
            break
        card = await company_card(inn)
        cards[inn] = {
            "advertiser": ad.get("company_name"),
            "creative": ad.get("title"),
            "fields": {
                c.field: {"value": c.value, "source_url": c.evidence.source_url}
                for c in card.claims
            },
            "errors": card.metadata,
        }
    return cards

# Inside an async function, choose one query.
# await advertisers(keyword="demo")
# await advertisers(domain="example.org")
```

For a supplied Yandex “О рекламодателе” block, call
`advertiser_inn(marking_text)`. It returns a single labeled 10- or 12-digit
candidate, or `None` if missing or ambiguous. It does not interpret an erid
as an INN. Check the registry match before using the result.

The first source for each field wins. Check `metadata` for failed providers.
A missing value is unknown. Revenue preserves the displayed amount and unit.
Public portals may change markup or require interactive verification.
The fallback uses Kontur.Focus requisites only, without Compass exports.

## Other reports

Each call below is a separate API request and may use credits. Results cover
one page. Preserve the raw creative when evaluating a match.

```python
from enrichfold import AdyntelProvider, KeysSoProvider

async def reports(domain, keyword, project_id):
    linkedin = await AdyntelProvider("linkedin").ads(domain=domain)
    meta = await AdyntelProvider("meta").ads(keyword=keyword)
    direct = KeysSoProvider("direct", base="msk")
    advertisers = await direct.ads(keyword=keyword)
    creatives = await direct.ads(domain=domain)
    network = await KeysSoProvider("rsya").ads(
        keyword=keyword, region="Москва", ad_type="Видео"
    )
    estimate = await direct.budget(domain)
    positions = await direct.organic(domain)
    tracker = await direct.ai_report(project_id)
    return linkedin, meta, advertisers, creatives, network, estimate, positions, tracker
```

Use the regional base for Direct and the region name and creative type for
RSYA. For a budget threshold, compare `estimate.get("average")` with your
cutoff only when present. This is a domain-wide contextual advertising
estimate. Individual creatives have no verified spend in these reports.

For synchronous research pipelines, pass a provider to `ProviderSpec` with
`reserved_units=1`. Ad providers read `Entity.company(domain=...)` or
`Entity.company(keyword=...)`. The three company providers take
`Entity.company(inn=...)`. A research unit counts one provider operation.
Vendor credits and HTTP request counts can differ.
