"""Firecrawl Search API: web results from ``POST /v2/search``, without page scraping.

Two credits per ten results. The dollar cost depends on the plan, so none is estimated.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from enrichfold.search.engines.base import SearchEngine, check_response
from enrichfold.search.options import SearchOptions, strip_extra_prefix
from enrichfold.search.types import SearchHit


class FirecrawlSearchEngine(SearchEngine):
    NAME = "firecrawl"
    REQUIRES_API_KEY = True

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("FIRECRAWL_API_KEY"))

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        body: dict[str, Any] = {"query": query, "limit": max(1, min(opts.count, 100))}
        if opts.country:
            body["country"] = opts.country.upper()
        body.update(strip_extra_prefix(opts.extra, "firecrawl_"))
        async with httpx.AsyncClient(timeout=float(opts.timeout_s)) as client:
            response = await client.post(
                "https://api.firecrawl.dev/v2/search",
                json=body,
                headers={"Authorization": f"Bearer {self.api_key or ''}"},
            )
        check_response(response)
        data = response.json()
        return [
            SearchHit(
                url=item["url"],
                title=item.get("title") or "",
                snippet=item.get("description") or "",
                raw=item,
            )
            for item in ((data.get("data") or {}).get("web") or [])[: opts.count]
            if isinstance(item, dict) and item.get("url")
        ]
