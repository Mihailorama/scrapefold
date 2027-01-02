"""Jina search: ``POST https://s.jina.ai/search``.

Reads ``JINA_API_KEY`` (or ai-utils' ``JINAAI_API_KEY``). Request search
snippets without reading each result page. Extra body fields go through
``jina_*`` extras.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import SearchEngine, check_response
from enrichfold.search.options import SearchOptions, strip_extra_prefix
from enrichfold.search.types import SearchHit

_ENDPOINT = "https://s.jina.ai/search"


def _build_body(query: str, opts: SearchOptions) -> dict[str, Any]:
    return {"q": query.replace('"', ""), **strip_extra_prefix(opts.extra, "jina_")}


class JinaSearchEngine(SearchEngine):
    NAME = "jina"
    REQUIRES_API_KEY = True

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("JINA_API_KEY") or os.getenv("JINAAI_API_KEY"))

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        headers = {
            "Authorization": f"Bearer {self.api_key or ''}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Respond-With": "no-content",
        }
        async with httpx.AsyncClient(timeout=float(opts.timeout_s)) as client:
            response = await client.post(_ENDPOINT, json=_build_body(query, opts), headers=headers)
            check_response(response)
            data = response.json()
        return [
            SearchHit(
                url=item["url"],
                title=item.get("title") or "",
                snippet=item.get("description") or "",
                published_at=parse_date(item.get("publishedTime") or item.get("published_time")),
                raw=item,
            )
            for item in data.get("data") or []
            if isinstance(item, dict) and item.get("url")
        ][: opts.count]


__all__ = ["JinaSearchEngine", "_build_body"]
