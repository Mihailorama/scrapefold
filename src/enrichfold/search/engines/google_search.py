"""``google``: the cheapest ready Google SERP provider, with fallback (ENRICHFOLD-36).

Tries ``GOOGLE_ORDER`` (cheapest first, prices per 1K searches as of
2026-12-13) and returns the first provider that answers. Hits keep the
provider's name in ``engine``. The default fused search uses this one engine
instead of every keyed Google provider, so a query is paid once.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from dataclasses import replace
from urllib.parse import urlparse

import httpx

from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit

logger = logging.getLogger(__name__)

GOOGLE_ORDER: tuple[str, ...] = (
    "serper",  # $1.00 -> $0.30
    "scrapingdog",  # ~$1 -> $0.26
    "dataforseo",  # live $2.00 (standard queue $0.60: dataforseo_standard)
    "brightdata",  # $1.50
    "searchapi",  # $1-4
    "serpapi_google",  # $9-25
)


def is_google_redirect(link: str) -> bool:
    """Google's opaque ``/goto?url=CAES...`` or ``/url?...url=CAES...`` links."""
    parsed = urlparse(link)
    return parsed.netloc.endswith("google.com") and parsed.path in ("/goto", "/url")


async def resolve_google_link(client: httpx.AsyncClient, link: str) -> str:
    """The target of a Google redirect link, or the link itself when Google
    answers with a JS page instead (it does for some datacenter IPs); the
    redirect link still opens the result in a browser."""
    if not is_google_redirect(link):
        return link
    try:
        response = await client.get(link, follow_redirects=False)
        # A 302, or a 200 whose body is Google's "302 Moved" page with the link.
        location = response.headers.get("location", "")
        if not location and (m := re.search(r'HREF="(https?://[^"]+)"', response.text)):
            location = html.unescape(m.group(1))
        if location.startswith("http") and not is_google_redirect(location):
            return location
    except httpx.HTTPError:
        pass
    return link


def ready_google_engines() -> list[SearchEngine]:
    from enrichfold.search.engines import get_search_engine

    engines = [get_search_engine(name)() for name in GOOGLE_ORDER]
    return [e for e in engines if e.is_available()]


class GoogleSearchEngine(SearchEngine):
    NAME = "google"
    REQUIRES_API_KEY = True

    def is_available(self) -> bool:
        return bool(ready_google_engines())

    async def search(self, query: str, opts: SearchOptions | None = None) -> list[SearchHit]:
        errors = []
        for engine in ready_google_engines():
            try:
                hits = await engine.search(query, opts)
            except SearchEngineError as exc:
                logger.warning("google: %s failed, trying the next provider: %s", engine.NAME, exc)
                errors.append(f"{engine.NAME}: {exc}")
                continue
            self.reported_cost_usd = engine.reported_cost_usd
            if self.reported_cost_usd is None:
                self.reported_cost_usd = engine.ESTIMATED_COST_USD
            if not any(is_google_redirect(h.url) for h in hits):
                return hits
            async with httpx.AsyncClient(timeout=10.0) as client:
                urls = await asyncio.gather(*(resolve_google_link(client, h.url) for h in hits))
            return [replace(h, url=u) for h, u in zip(hits, urls, strict=True)]
        raise SearchEngineError(self.NAME, "; ".join(errors) or "no Google provider has a key")

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:  # pragma: no cover
        raise NotImplementedError


__all__ = ["GOOGLE_ORDER", "GoogleSearchEngine", "ready_google_engines"]
