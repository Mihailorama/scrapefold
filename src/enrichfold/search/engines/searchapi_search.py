"""SearchApi.io Google search: ``GET https://www.searchapi.io/api/v1/search``
with ``engine=google`` (ENRICHFOLD-36).

Key: ``SEARCHAPI_API_KEY``, sent as a Bearer header. ``gl`` / ``hl`` come from
``opts.country`` / ``opts.language``. Hits come from ``organic_results``
(``link``, ``title``, ``snippet``).
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import SearchEngine, check_response
from enrichfold.search.options import SearchOptions, strip_extra_prefix
from enrichfold.search.types import SearchHit

_ENDPOINT = "https://www.searchapi.io/api/v1/search"


def build_params(query: str, opts: SearchOptions) -> dict[str, Any]:
    params: dict[str, Any] = {"engine": "google", "q": query}
    if opts.country:
        params["gl"] = opts.country
    if opts.language:
        params["hl"] = opts.language
    params.update(strip_extra_prefix(opts.extra, "searchapi_"))
    return params


class SearchApiSearchEngine(SearchEngine):
    NAME = "searchapi"
    REQUIRES_API_KEY = True
    ESTIMATED_COST_USD = 0.004

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("SEARCHAPI_API_KEY"))

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        async with httpx.AsyncClient(timeout=float(opts.timeout_s)) as client:
            response = await client.get(
                _ENDPOINT,
                params=build_params(query, opts),
                headers={"Authorization": f"Bearer {self.api_key or ''}"},
            )
        check_response(response)
        return [
            SearchHit(
                url=i["link"],
                title=i.get("title") or "",
                snippet=i.get("snippet") or "",
                published_at=parse_date(i.get("iso_date") or i.get("date")),
                raw=i,
            )
            for i in response.json().get("organic_results") or []
            if isinstance(i, dict) and i.get("link")
        ][: opts.count]


__all__ = ["SearchApiSearchEngine", "build_params"]
