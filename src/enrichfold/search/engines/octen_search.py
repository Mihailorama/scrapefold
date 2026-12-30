"""Octen Web Search API: ``POST /search`` with query-relevant highlights."""

from __future__ import annotations

import os
from typing import Any

import httpx

from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import SearchEngine, check_response
from enrichfold.search.options import SearchOptions, strip_extra_prefix
from enrichfold.search.types import SearchHit


class OctenSearchEngine(SearchEngine):
    NAME = "octen"
    REQUIRES_API_KEY = True
    ESTIMATED_COST_USD = 0.001  # $1 per 1K calls, 2026-12-30

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("OCTEN_API_KEY"))

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        body: dict[str, Any] = {"query": query, "count": max(1, min(opts.count, 100))}
        if opts.language:
            body["language"] = [opts.language.lower()]
        if opts.country:
            body["user_location"] = {"type": "approximate", "country": opts.country.upper()}
        body.update(strip_extra_prefix(opts.extra, "octen_"))
        async with httpx.AsyncClient(timeout=float(opts.timeout_s)) as client:
            response = await client.post(
                "https://api.octen.ai/search",
                json=body,
                headers={"x-api-key": self.api_key or ""},
            )
        check_response(response)
        data = response.json()
        if data.get("code"):  # 0 is success; errors can carry a business code
            raise RuntimeError(f"Octen error {data['code']}: {str(data.get('msg'))[:200]}")
        return [
            SearchHit(
                url=item["url"],
                title=item.get("title") or "",
                snippet=item.get("highlight") or "",
                published_at=parse_date(item.get("time_published")),
                raw=item,
            )
            for item in ((data.get("data") or {}).get("results") or [])[: opts.count]
            if isinstance(item, dict) and item.get("url")
        ]
