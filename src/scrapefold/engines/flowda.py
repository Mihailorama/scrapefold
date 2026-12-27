"""FlowdaEngine — paid page extraction via openapi.flowda.ai/v1/extract.

Pure REST, no SDK. Returns Markdown fetched live (a cache hit is reported in meta).
On the anti-bot bench of 2026-12-08 it passed 37 of 61 pages alone and 17 that the free
ladder missed (SCRAPEFOLD-17).

==========================  ==========================  ======================================
Flowda parameter            Unified option              Notes
==========================  ==========================  ======================================
``url``                     (url)
``formats``                 —                           always ``["markdown", "raw_html"]``
``country``                 ``country``                 two letters
``timeout_ms``              ``timeout_s``               whole-call budget
``wait_for_ms``             ``wait_ms``                 capped at half of ``timeout_ms``
``headers``                 ``custom_headers``          forces a cache bypass at Flowda
``advanced_mode``           ``stealth``                 vendor escalation; slower (~27 s)
anything else               ``extra["flowda_<name>"]``  e.g. ``flowda_max_age_ms=0``
==========================  ==========================  ======================================
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import httpx

from scrapefold.engines.base import EngineCapabilities, EngineError, ScrapeEngine
from scrapefold.html_to_text import html_to_both
from scrapefold.options import ScrapeOptions, strip_extra_prefix
from scrapefold.result import ScrapeResult

logger = logging.getLogger(__name__)

_ENDPOINT = "https://openapi.flowda.ai/v1/extract"


def _adapt(opts: ScrapeOptions, url: str) -> dict[str, Any]:
    timeout_ms = int(opts.timeout_s * 1000)
    body: dict[str, Any] = {
        "url": url,
        "formats": ["markdown", "raw_html"],
        "timeout_ms": timeout_ms,
    }
    if opts.country:
        body["country"] = opts.country.lower()
    if opts.wait_ms:
        body["wait_for_ms"] = min(opts.wait_ms, timeout_ms // 2)
    if opts.custom_headers:
        body["headers"] = dict(opts.custom_headers)
    if opts.stealth:
        body["advanced_mode"] = True
    body.update(strip_extra_prefix(opts.extra, "flowda_"))
    return body


class FlowdaEngine(ScrapeEngine):
    """Scraping engine backed by the Flowda extract API (``FLOWDA_API_KEY``)."""

    NAME = "flowda"
    CAPABILITIES = EngineCapabilities(
        js_rendering=True,
        stealth=True,
        screenshot=False,
        # ponytail: price per credit not published yet; 1 credit per page observed.
        estimated_cost_usd=0.001,
        billing_unit="call",
        requires_api_key=True,
        proxy_type="none",
        default_timeout_s=60,
        bills_failed_attempts=True,  # 63 credits for 61 bench pages, failures included
    )
    SUPPORTED_OPTIONS = frozenset(
        {"country", "wait_ms", "custom_headers", "stealth", "timeout_s", "extra"}
    )

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("FLOWDA_API_KEY"))

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        # Our own timeout is a few seconds longer than the budget Flowda is given.
        async with httpx.AsyncClient(timeout=float(opts.timeout_s) + 5) as client:
            for attempt in range(2):
                response = await client.post(
                    _ENDPOINT,
                    json=_adapt(opts, url),
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
                try:
                    payload = response.json()
                except ValueError:
                    payload = {}
                if (
                    attempt
                    or opts.extra.get("_batch")
                    or response.status_code != 429
                    or payload.get("code") not in (13000, 16003)
                ):
                    break
                delay = response.headers.get("Retry-After", "1")
                if not delay.isdecimal() or int(delay) > 5:
                    break
                await asyncio.sleep(int(delay))
        if opts.extra.get("_batch") and response.status_code == 429:
            raise EngineError.from_response(self.NAME, response, "HTTP 429")
        if response.status_code >= 400 or payload.get("code") != 0:
            raise EngineError(
                engine=self.NAME,
                message=f"HTTP {response.status_code} code={payload.get('code')} "
                f"{payload.get('message', response.text[:200])}",
            )
        data = payload.get("data") or {}
        outputs = data.get("outputs") or {}
        meta = data.get("meta") or {}
        result = meta.get("result") or {}
        html = outputs.get("raw_html")
        markdown = outputs.get("markdown") or ""
        text = html_to_both(html, base_url=url)[0] if html else markdown
        return ScrapeResult(
            url=url,
            text=text,
            markdown=markdown,
            html=html,
            engine=self.NAME,
            elapsed_ms=0,
            cost_usd=0.001 * (data.get("credits_used") or 1),
            meta={
                "status_code": result.get("status_code"),
                "final_url": result.get("final_url"),
                "flowda_strategy": meta.get("strategy_used"),
                "flowda_cache_hit": meta.get("cache_hit"),
                "flowda_credits": data.get("credits_used"),
            },
        )


__all__ = ["FlowdaEngine"]
