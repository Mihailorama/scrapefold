"""Opt-in SproutsData document search (SCRAPEFOLD-74)."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import httpx

from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit

_CATEGORIES = ("news_article", "funding_round", "job_opening")


class SproutsDataSearchEngine(SearchEngine):
    NAME = "sproutsdata"

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__((api_key or os.getenv("SPROUTS_API_KEY") or "").strip())

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        if not self.api_key:
            raise SearchEngineError(self.NAME, "Set SPROUTS_API_KEY for document search")
        category = opts.extra.get("sproutsdata_category", "news_article")
        prefix, separator, text = query.partition(":")
        if separator and prefix in _CATEGORIES:
            category, query = prefix, text.strip()
        if category not in _CATEGORIES or not query.strip() or opts.count < 1:
            raise SearchEngineError(
                self.NAME, "Expected a document category, query and positive count"
            )
        async with httpx.AsyncClient(timeout=opts.timeout_s) as client:
            response = await client.post(
                "https://api.sproutsdata.ai/v1/search",
                headers={"X-API-Key": self.api_key},
                json={"category": category, "query": query, "limit": min(opts.count, 100)},
            )
        response.raise_for_status()
        data = response.json()
        meta = data.get("meta")
        if isinstance(meta, dict):
            self._report_cost(meta.get("charged_usd"))
        hits = []
        for row in data["results"]:
            if row["category"] != category:
                raise SearchEngineError(self.NAME, "Unexpected document category")
            url = row.get("url") or row.get("link") or row.get("source_url") or row.get("job_url")
            if (
                not isinstance(url, str)
                or urlsplit(url).scheme not in ("https", "http")
                or not urlsplit(url).hostname
            ):
                continue
            hits.append(
                SearchHit(
                    url=url,
                    title=str(
                        row.get("title")
                        or row.get("job_title")
                        or row.get("company_name")
                        or row["id"]
                    ),
                    snippet=str(
                        row.get("summary") or row.get("description") or row.get("snippet") or ""
                    ),
                    published_at=parse_date(
                        row.get("published_at")
                        or row.get("published_date")
                        or row.get("posted_at")
                        or row.get("date")
                    ),
                    raw=row,
                )
            )
        return hits
