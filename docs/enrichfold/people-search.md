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
