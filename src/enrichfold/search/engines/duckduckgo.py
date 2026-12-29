"""DuckDuckGoSearchEngine — keyless default via the DDG HTML endpoint.

This engine scrapes the ``https://html.duckduckgo.com/html/`` results page with a
stdlib :class:`html.parser.HTMLParser` (no bs4 dependency) and unwraps DDG's
``/l/?uddg=`` redirect links to the real target URLs.

Best-effort by nature: this is HTML scraping of a page DuckDuckGo can change at
any time. If the markup shifts and parsing yields nothing, ``_search`` returns
an empty list rather than raising, so the engine degrades quietly in a fusion
fan-out instead of failing the whole search.
"""

from __future__ import annotations

import logging
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit

logger = logging.getLogger(__name__)

_ENDPOINT = "https://html.duckduckgo.com/html/"
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def _unwrap_ddg(href: str) -> str:
    """Resolve a DDG ``/l/?uddg=<encoded>`` redirect to the real target URL.

    Direct (non-redirect) hrefs are returned unchanged; protocol-relative hrefs
    get an ``https:`` scheme.
    """
    if not href:
        return ""
    parsed = urlparse(href)
    if parsed.path.startswith("/l/") and "duckduckgo.com" in parsed.netloc:
        uddg = parse_qs(parsed.query).get("uddg")
        return unquote(uddg[0]) if uddg else ""
    if not parsed.scheme and href.startswith("//"):
        return f"https:{href}"
    return href


class _DDGResultParser(HTMLParser):
    """Collect result links, snippets and optional timestamps beside the URL."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._in_extras = False
        self._current_href: str | None = None
        self._current_result: dict[str, str] | None = None
        self._title_parts: list[str] = []
        self._snippet_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in ("a", "div"):
            return
        attrd = dict(attrs)
        classes = (attrd.get("class") or "").split()
        if tag == "div":
            if "result" in classes:
                self._current_result = None
            self._in_extras = "result__extras__url" in classes
        elif "result__a" in classes:
            self._in_title = True
            self._current_href = attrd.get("href")
            self._title_parts = []
        elif "result__snippet" in classes:
            self._in_snippet = True
            self._snippet_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        elif self._in_snippet:
            self._snippet_parts.append(data)
        elif self._in_extras and self._current_result and (date := parse_date(data)):
            self._current_result["published_at"] = date

    def handle_endtag(self, tag: str) -> None:
        if tag == "div":
            self._in_extras = False
        if tag != "a":
            return
        if self._in_title:
            self._in_title = False
            url = _unwrap_ddg(self._current_href or "")
            title = "".join(self._title_parts).strip()
            self._current_href = None
            self._current_result = {"url": url, "title": title, "snippet": ""} if url else None
            if self._current_result:
                self.results.append(self._current_result)
        elif self._in_snippet:
            self._in_snippet = False
            snippet = "".join(self._snippet_parts).strip()
            if self._current_result and not self._current_result["snippet"]:
                self._current_result["snippet"] = snippet


class DuckDuckGoSearchEngine(SearchEngine):
    """Keyless DuckDuckGo HTML search engine (best-effort scraping)."""

    NAME = "duckduckgo"
    REQUIRES_API_KEY = False
    ESTIMATED_COST_USD = 0.0

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        params = {"q": query}
        headers = {"User-Agent": _USER_AGENT}

        async with httpx.AsyncClient(timeout=float(opts.timeout_s)) as client:
            response = await client.get(_ENDPOINT, params=params, headers=headers)
            response.raise_for_status()
            html = response.text
        if response.status_code == 202 or "anomaly-modal" in html:
            # DuckDuckGo's bot check; never solved here, use a keyed engine instead.
            raise SearchEngineError(self.NAME, "DuckDuckGo returned a bot check")

        parser = _DDGResultParser()
        try:
            parser.feed(html)
        except Exception:  # pragma: no cover - defensive against odd markup
            logger.debug("duckduckgo html parse failed", exc_info=True)
            return []

        hits: list[SearchHit] = []
        for item in parser.results[: opts.count]:
            raw: dict[str, Any] = dict(item)
            hits.append(
                SearchHit(
                    url=item["url"],
                    title=item["title"],
                    snippet=item["snippet"],
                    published_at=item.get("published_at"),
                    raw=raw,
                )
            )
        return hits


__all__ = ["DuckDuckGoSearchEngine"]
