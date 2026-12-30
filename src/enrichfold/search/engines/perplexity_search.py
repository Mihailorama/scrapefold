"""Perplexity Search API: ranked results from ``POST /search``, no generated answer.

``fast`` ($1 per 1K requests) is the default. ``extra={"perplexity_search_type": "web"}``
selects the $5 index. Cited answers live in ``enrichfold.search.answer``.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import SearchEngine, check_response
from enrichfold.search.options import SearchOptions, strip_extra_prefix
from enrichfold.search.types import SearchHit


class PerplexitySearchEngine(SearchEngine):
    NAME = "perplexity"
    REQUIRES_API_KEY = True

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(
            api_key or os.getenv("PERPLEXITY_API_KEY") or os.getenv("PERPLEXITYAI_API_KEY")
        )

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        body: dict[str, Any] = {
            "query": query,
            "max_results": max(1, min(opts.count, 20)),
            "search_type": "fast",
        }
        if opts.language:
            body["search_language_filter"] = [opts.language.lower()]
        if opts.country:
            body["country"] = opts.country.upper()
        body.update(strip_extra_prefix(opts.extra, "perplexity_"))
        async with httpx.AsyncClient(timeout=float(opts.timeout_s)) as client:
            response = await client.post(
                "https://api.perplexity.ai/search",
                json=body,
                headers={"Authorization": f"Bearer {self.api_key or ''}"},
            )
        check_response(response)
        # List prices on 2026-12-30. Only successful requests are billed.
        self._report_cost(0.001 if body["search_type"] == "fast" else 0.005)
        return [
            SearchHit(
                url=item["url"],
                title=item.get("title") or "",
                snippet=item.get("snippet") or "",
                published_at=parse_date(item.get("date")),
                raw=item,
            )
            for item in (response.json().get("results") or [])[: opts.count]
            if isinstance(item, dict) and item.get("url")
        ]
