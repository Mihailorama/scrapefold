"""Opt-in LurkAPI keyword search for X posts and Instagram Reels.

Both GET endpoints take ``query``. Set ``extra={"lurkapi_platform": "instagram"}``
for Reels. Limit the first page locally since each additional page costs credits.
"""

from __future__ import annotations

from time import gmtime, strftime

import httpx

from enrichfold.config import setting
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit


class LurkAPISearchEngine(SearchEngine):
    NAME = "lurkapi"
    API_KEY_ENV = "LURKAPI_API_KEY"

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__((api_key or setting(self.API_KEY_ENV)).strip())

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        if not self.api_key:
            raise SearchEngineError(self.NAME, "Set LURKAPI_API_KEY for social search")
        platform = opts.extra.get("lurkapi_platform", "x")
        if platform in ("x", "twitter"):
            path, field = "/v1/twitter/search", "tweets"
        elif platform == "instagram":
            path, field = "/v2/instagram/reels/search", "reels"
        else:
            raise SearchEngineError(self.NAME, "Expected lurkapi_platform 'x' or 'instagram'")
        if not query.strip() or opts.count < 1:
            raise SearchEngineError(self.NAME, "Expected a query and positive count")

        # LurkAPI rejects the default HTTPX user agent (SCRAPEFOLD-33).
        async with httpx.AsyncClient(timeout=opts.timeout_s) as client:
            response = await client.get(
                f"https://api.lurkapi.com{path}",
                params={"query": query},
                headers={"x-api-key": self.api_key, "User-Agent": "scrapefold"},
            )
        if response.is_error:
            raise SearchEngineError(self.NAME, f"HTTP {response.status_code}")

        hits = []
        for post in response.json()[field]:
            url = post.get("url") if isinstance(post, dict) else None
            if not isinstance(url, str) or not url.startswith("https://"):
                continue
            if field == "tweets":
                profile = post.get("author") or {}
                handle, name = profile.get("handle"), profile.get("name")
                date = (post.get("created_at") or "")[:10]
                text = post.get("text") or ""
            else:
                profile = post.get("user") or {}
                handle, name = profile.get("username"), profile.get("full_name")
                seconds = post.get("taken_at")
                date = strftime("%Y-%m-%d", gmtime(seconds)) if seconds is not None else ""
                text = post.get("caption") or ""
            author = f"@{handle}" if handle else name
            hits.append(
                SearchHit(
                    url=url,
                    title=name or author or text[:100] or url,
                    snippet=" · ".join(filter(None, (author, date, text))),
                    raw=post,
                )
            )
            if len(hits) == opts.count:
                break
        return hits
