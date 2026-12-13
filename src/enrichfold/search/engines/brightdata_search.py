"""Bright Data SERP API: Google results as parsed JSON (ENRICHFOLD-35).

``POST https://api.brightdata.com/request`` with ``{"zone", "url", "format":
"raw"}``, where ``url`` is a Google search URL with ``brd_json=1``; the reply
is Google's page parsed to JSON, organic results under ``organic`` (``link``,
``title``, ``description``). Keys: ``BRIGHTDATA_API_KEY`` and the SERP zone
name in ``BRIGHTDATA_SERP_ZONE``; both are required. ``gl`` / ``hl`` come from
``opts.country`` / ``opts.language``. Most result links come back as opaque
``google.com/goto?url=...`` redirects; each is resolved with one request to
its 302 target. Google answers some IPs (datacenters) with a JS page
instead; then the ``goto`` link is kept, as it still opens in a browser.
"""

from __future__ import annotations

import asyncio
import html
import os
import re
from urllib.parse import urlencode, urlparse

import httpx

from enrichfold.search.engines.base import (
    SearchEngine,
    SearchEngineError,
    check_response,
)
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit

_ENDPOINT = "https://api.brightdata.com/request"


def build_url(query: str, opts: SearchOptions) -> str:
    params = {"q": query, "brd_json": 1}  # Bright Data drops num
    if opts.country:
        params["gl"] = opts.country
    if opts.language:
        params["hl"] = opts.language
    return "https://www.google.com/search?" + urlencode(params)


class BrightDataSearchEngine(SearchEngine):
    NAME = "brightdata"
    REQUIRES_API_KEY = True

    def __init__(self, api_key: str | None = None, zone: str | None = None) -> None:
        super().__init__(api_key or os.getenv("BRIGHTDATA_API_KEY"))
        self.zone = zone or os.getenv("BRIGHTDATA_SERP_ZONE")

    def is_available(self) -> bool:
        return bool(self.api_key and self.zone)

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        body = {"zone": self.zone, "url": build_url(query, opts), "format": "raw"}
        headers = {"Authorization": f"Bearer {self.api_key or ''}"}
        data = None
        async with httpx.AsyncClient(timeout=float(opts.timeout_s)) as client:
            for _ in range(
                2
            ):  # the SERP zone now and then replies with a non-JSON page
                response = await client.post(_ENDPOINT, json=body, headers=headers)
                check_response(response)
                try:
                    data = response.json()
                    break
                except ValueError:
                    continue
        if data is None:
            raise SearchEngineError(
                self.NAME, f"non-JSON reply: {response.text[:120]!r}"
            )
        items = [
            i
            for i in data.get("organic") or []
            if isinstance(i, dict) and i.get("link")
        ][: opts.count]
        async with httpx.AsyncClient(timeout=10.0) as client:
            urls = await asyncio.gather(*(_resolve(client, i) for i in items))
        return [
            SearchHit(
                url=url,
                title=item.get("title") or "",
                snippet=item.get("description") or "",
                raw=item,
            )
            for url, item in zip(urls, items, strict=True)
        ]


async def _resolve(client: httpx.AsyncClient, item: dict) -> str:
    link = item["link"]
    if not (urlparse(link).netloc.endswith("google.com") and "/goto" in link):
        return link
    try:
        response = await client.get(link, follow_redirects=False)
        # A 302, or a 200 whose body is Google's "302 Moved" page with the link.
        location = response.headers.get("location", "")
        if not location and (m := re.search(r'HREF="(https?://[^"]+)"', response.text)):
            location = html.unescape(m.group(1))
        if location.startswith("http") and "google.com/" not in location[:30]:
            return location
    except httpx.HTTPError:
        pass
    # Google answers some IPs (datacenters) with a JS page instead: keep the goto
    # link, which still opens the result in a browser.
    return link


__all__ = ["BrightDataSearchEngine", "build_url"]
