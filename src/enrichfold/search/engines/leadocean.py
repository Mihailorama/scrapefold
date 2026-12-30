"""Explicit LeadOcean people search (SCRAPEFOLD-105)."""

from __future__ import annotations

import os
from dataclasses import asdict

from enrichfold.leadocean import LeadOceanClient
from enrichfold.search.engines.base import SearchEngine
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit


class LeadOceanSearchEngine(SearchEngine):
    NAME = "leadocean"

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__((api_key or os.getenv("LEADOCEAN_API_KEY") or "").strip())

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        if not query.strip():
            raise ValueError("Provide a LeadOcean query")
        client = LeadOceanClient(self.api_key)
        try:
            fields = opts.extra.get("leadocean_people") or {"query": query}
            people = await client.search_people(**fields, opts=opts)
        finally:
            self.records_used = client.records_used
        return [
            SearchHit(
                url=person.profile_url,
                title=" - ".join(filter(None, (person.name, person.headline, person.company))),
                snippet=person.snippet,
                raw=asdict(person),
            )
            for person in people
            if person.profile_url
        ]
