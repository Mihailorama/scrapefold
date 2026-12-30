## People search

`search_people` searches for public LinkedIn profiles through Enrichfold's web
search engines. Supply at least one of the four search terms. This example
uses DuckDuckGo without an API key.

```python
from enrichfold.search import SearchOptions, search_people

leads = await search_people(
    role="Head of Sales",
    company="Acme Labs",
    location="Berlin",
    keywords="B2B SaaS",
    opts=SearchOptions(engines=("duckduckgo",), count=10),
)
for lead in leads:
    print(lead.name, lead.headline, lead.company, lead.profile_url)
```

The function implements the async `PeopleSearchProvider` interface. It passes
`opts` to `search`, which uses the available engines by default. The count
limits search results before filtering. Only the highest-ranked result for
each normalized profile URL survives, so you may receive fewer leads.

Each `PersonProfile` includes the source engine and snippet. Names, headlines,
companies and locations come from titles and snippets and may be empty or
outdated. Treat these leads as unverified until you check the linked profiles.

## LeadOcean

Set `LEADOCEAN_API_KEY` to opt in. The default search never calls LeadOcean.
Use a city for `location`. The other filters match job titles, company names
and profile keywords. Brackets request an exact title or company name.

```python
from enrichfold import LeadOceanClient
from enrichfold.search import SearchOptions, search_people

client = LeadOceanClient()
terms = dict(role="VP Sales", company="Example", location="Berlin")
size = await client.count_people(**terms)
if size["total"]:
    leads = await search_people(**terms, provider=client.search_people,
                                opts=SearchOptions(count=5))
    if leads and leads[0].profile_url:
        person = await client.enrich_person(linkedin_url=leads[0].profile_url)

companies = await client.count_companies(domain=["example.org"])
if companies["total"]:
    rows = await client.search_companies(domain=["example.org"], limit=1)
    company = await client.enrich_company("example.org")
print(client.records_used)
```

Both counts are free. Company methods use native [LeadOcean](https://leadocean.io/docs)
filters and return the response data. Lookups accept a domain for companies
or exactly one of `linkedin_url` and `work_email` for people. Person enrichment
returns `work_email`, its `email_status`, `phones`, and the first current
`company` and `title`, which can be a board role.

`client.records_used` sums `meta.credits`. Requests are paced at five per second
per process. Short HTTP 429 responses retry twice using `Retry-After`.
`search_people` also accepts `SearchOptions(engines=("leadocean",))` and keeps
profiles without URLs. Mixed searches and `enrichfold search "Example" --engines leadocean --json`
require a LinkedIn URL for each result. The CLI reports `records_used` even
if some records have no URL.
