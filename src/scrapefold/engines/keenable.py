"""Keenable search and clean-markdown page fetch over its REST API.

Native parameter surface
------------------------

========================  =================================  =============================
Keenable field            Unified source                     Notes
========================  =================================  =============================
``X-API-Key``             ``KEENABLE_API_KEY`` / constructor  Optional; raises rate limits
``urls``                  target URL                          POST /v1/fetch
retrieval.max_age_hours   ``keenable_max_age_hours``          keenable_live=True maps to 0
content.max_chars         ``keenable_max_chars``              Fetch mode
content.prompt                ``keenable_prompt``                 Fetch mode
``query``                 target / ``keenable_query``          Search mode
search filters            matching ``keenable_*`` extras      Search mode
========================  =================================  =============================

Set ``opts.extra["keenable_mode"] = "search"`` for search. Without a key,
the same requests use Keenable's public endpoints with the required app title.
"""

from __future__ import annotations

import os
import re
from dataclasses import replace
from typing import Any

import httpx

from scrapefold.crawler.polite import pace_provider
from scrapefold.engines.base import EngineCapabilities, EngineError, ScrapeEngine
from scrapefold.html_to_text import json_to_scrape_text, markdown_to_text
from scrapefold.options import ScrapeOptions, strip_extra_prefix
from scrapefold.result import ScrapeResult

_BASE_URL = "https://api.keenable.ai"
_COST_PER_CALL_USD = 0.004
_SEARCH_FIELDS = (
    "site",
    "acquired_after",
    "acquired_before",
    "published_after",
    "published_before",
    "query_time",
    "snippet_max_length",
    "max_results",
)


def _build_request(url: str, opts: ScrapeOptions) -> tuple[str, dict[str, Any]]:
    extra = strip_extra_prefix(opts.extra, "keenable_")
    mode = str(extra.get("mode", "fetch"))
    if mode == "fetch":
        payload: dict[str, Any] = {"urls": [url]}
        content = {key: extra[key] for key in ("max_chars", "prompt") if key in extra}
        if content:
            payload["content"] = content
        age = extra.get("max_age_hours", 0 if extra.get("live") else None)
        if age is not None:
            payload["retrieval"] = {"max_age_hours": age}
        return mode, payload
    if mode == "search":
        return mode, {"query": str(extra.get("query", url))} | {
            key: extra[key] for key in _SEARCH_FIELDS if key in extra
        }
    raise ValueError(f"unknown keenable_mode: {mode!r}")


class KeenableEngine(ScrapeEngine):
    """Keenable REST engine; works keyed or via the rate-limited public API."""

    NAME = "keenable"
    FETCH_INTERVAL_S = 1 / 10
    CAPABILITIES = EngineCapabilities(
        estimated_cost_usd=_COST_PER_CALL_USD,
        requires_api_key=False,
        output_native_markdown=True,
        free_tier=True,
        avg_response_mb_estimate=0.5,
    )
    SUPPORTED_OPTIONS = frozenset({"timeout_s", "extra", "polite_state_dir", "polite_max_wait_s"})

    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        super().__init__(api_key or os.getenv("KEENABLE_API_KEY"))
        self.base_url = (base_url or os.getenv("KEENABLE_API_URL") or _BASE_URL).rstrip("/")

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        mode, payload = _build_request(url, opts)
        key = None if opts.extra.get("keenable_keyless") else self.api_key
        suffix = "" if key else "/public"
        headers = {"X-API-Key": key} if key else {"X-Keenable-Title": "scrapefold"}

        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=float(opts.timeout_s)
        ) as client:
            if mode == "fetch":
                await pace_provider(self.NAME, self.FETCH_INTERVAL_S, opts)
                # Keyless responses omit usage.sku. Request an unambiguous source.
                if not key:
                    payload.setdefault("retrieval", {"max_age_hours": -1})
            response = await client.post(f"/v1/{mode}{suffix}", json=payload, headers=headers)
            if response.is_error:
                try:
                    error = response.json()
                except ValueError:
                    error = {}
                detail = (
                    (error.get("message") or error.get("error") or response.text)
                    if isinstance(error, dict)
                    else response.text
                )
                exc = EngineError.from_response(
                    self.NAME, response, f"HTTP {response.status_code}: {detail}"
                )
                if response.status_code in (429, 503) and exc.retry_after_s is None:
                    wait = re.search(r"\((\d+(?:\.\d+)?)s\),?\s*then retry", str(detail), re.I)
                    if wait:
                        exc = replace(exc, retry_after_s=float(wait[1]))
                raise exc
            data = response.json()

        if mode == "fetch":
            data = data["results"][0] if data.get("results") else data
            if data.get("error"):
                error = data["error"]
                raise EngineError(self.NAME, str(error), status_code=error.get("status"))
            markdown = str(data.get("content") or "")
            text = markdown_to_text(markdown)
        else:
            text, markdown = json_to_scrape_text(data)

        usage = data.get("usage") or {}
        live = usage.get("sku") == "fetch.live" or (
            not usage and payload.get("retrieval", {}).get("max_age_hours") == 0
        )
        return ScrapeResult(
            url=str(data.get("url") or url),
            text=text,
            markdown=markdown,
            html=None,
            json=data,
            engine=self.NAME,
            elapsed_ms=0,
            cost_usd=_COST_PER_CALL_USD if key and usage.get("paid", True) else 0.0,
            meta={
                "status_code": response.status_code,
                "keenable_mode": mode,
                "content_source": "live" if live and not data.get("stale") else "index",
                "copy_date": data.get("acquired_at"),
                **{
                    key: data[key]
                    for key in ("title", "description", "author", "published_at")
                    if data.get(key) is not None
                },
            },
        )


__all__ = ["KeenableEngine", "_build_request"]
