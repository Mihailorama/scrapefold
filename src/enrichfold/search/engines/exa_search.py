"""ExaSearchEngine — neural / keyword web search via https://api.exa.ai/search.

Pure REST, no SDK. Exa returns a ``results`` array; each item carries a URL,
title, and (optionally) text or highlight snippets.

Native parameter surface
------------------------

==============================  ===============================  ==============================
Exa field                       Unified source                   Notes
==============================  ===============================  ==============================
``x-api-key`` header            ``EXA_API_KEY`` / constructor     Required auth
``query`` (body)                ``query``                         Required
``numResults`` (body)           ``opts.count``                    Result count
``type`` (body)                 constant ``"auto"``               Neural / keyword auto-select
``exa_*`` (body)                ``opts.extra["exa_*"]``           Forwarded as extra body params
==============================  ===============================  ==============================
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, replace
from decimal import ROUND_CEILING, Decimal
from typing import Any

import httpx

from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions, strip_extra_prefix
from enrichfold.search.types import SearchHit

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.exa.ai"


def _build_body(query: str, opts: SearchOptions) -> dict[str, Any]:
    """Map unified ``SearchOptions`` to the Exa search request body."""
    body: dict[str, Any] = {"query": query, "numResults": opts.count, "type": "auto"}
    body.update(strip_extra_prefix(opts.extra, "exa_"))
    return body


def _snippet_for(result: dict[str, Any]) -> str:
    text = result.get("text", "") or ""
    if text:
        return str(text)
    highlights = result.get("highlights") or [""]
    return str(highlights[0]) if highlights else ""


@dataclass(frozen=True)
class ExaSearchReceipt:
    hits: list[SearchHit]
    cost_usd_micros: int | None


def _cost_usd(data: dict[str, Any]) -> Decimal | None:
    charge = data.get("costDollars")
    total = charge.get("total") if isinstance(charge, dict) else None
    if type(total) in (float, int):
        dollars = Decimal(str(total))
        if dollars.is_finite() and dollars >= 0:
            return dollars
    return None


class ExaSearchEngine(SearchEngine):
    """Exa web search engine (https://api.exa.ai/search)."""

    NAME = "exa"
    REQUIRES_API_KEY = True
    ESTIMATED_COST_USD = 0.007  # Auto, up to 10 results

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("EXA_API_KEY"))

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        data = await self._request(query, opts)
        self._report_cost(_cost_usd(data))
        return self._hits(data)

    async def search_with_receipt(
        self, query: str, opts: SearchOptions | None = None
    ) -> ExaSearchReceipt:
        """Return the provider's cost even when the response has no hits."""
        try:
            data = await self._request(query, opts or SearchOptions())
        except (httpx.HTTPError, ValueError) as exc:
            raise SearchEngineError(self.NAME, type(exc).__name__) from exc
        dollars = _cost_usd(data)
        micros = None
        if dollars is not None:
            micros = int((dollars * 1_000_000).to_integral_value(rounding=ROUND_CEILING))
        hits = [
            replace(hit, rank=rank, engine=self.NAME) for rank, hit in enumerate(self._hits(data))
        ]
        return ExaSearchReceipt(hits, micros)

    async def _request(self, query: str, opts: SearchOptions) -> dict[str, Any]:
        body = _build_body(query, opts)
        headers = {"x-api-key": self.api_key or "", "Content-Type": "application/json"}

        async with httpx.AsyncClient(timeout=float(opts.timeout_s), base_url=_BASE_URL) as client:
            response = await client.post("/search", json=body, headers=headers)
            response.raise_for_status()
            data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Invalid Exa response")
        return data

    @staticmethod
    def _hits(data: dict[str, Any]) -> list[SearchHit]:
        hits: list[SearchHit] = []
        for result in data.get("results") or []:
            if not isinstance(result, dict):
                continue
            url = result.get("url")
            if not url:
                continue
            hits.append(
                SearchHit(
                    url=url,
                    title=result.get("title", "") or "",
                    snippet=_snippet_for(result),
                    published_at=parse_date(result.get("publishedDate")),
                    raw=dict(result),
                )
            )
        return hits


__all__ = ["ExaSearchEngine", "ExaSearchReceipt", "_build_body"]
