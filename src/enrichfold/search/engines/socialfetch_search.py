"""Opt-in Social Fetch keyword search (SCRAPEFOLD-127).

All three GET routes take query. Only X takes limit (best effort, up to 20).
Stay on the first page and omit Instagram's separately billed country filter.
"""

from __future__ import annotations

import httpx

from enrichfold.config import setting
from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit


class SocialFetchSearchEngine(SearchEngine):
    NAME = "socialfetch"
    API_KEY_ENV = "SOCIALFETCH_API_KEY"

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__((api_key or setting(self.API_KEY_ENV)).strip())

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        self.credits_charged = None
        if not self.api_key:
            raise SearchEngineError(self.NAME, "Set SOCIALFETCH_API_KEY for social search")
        if not query.strip() or len(query) > 512 or opts.count < 1:
            raise SearchEngineError(
                self.NAME, "Expected a query of 1-512 characters and positive count"
            )

        platform = opts.extra.get("socialfetch_platform", "x")
        params = {"query": query}
        if platform in ("x", "twitter"):
            path, field = "/v1/twitter/search", "tweets"
            params["limit"] = str(min(opts.count, 20))
        elif platform == "linkedin":
            path, field = "/v1/linkedin/posts/search", "posts"
        elif platform == "instagram":
            path, field = "/v2/instagram/reels/search", "media"
        else:
            raise SearchEngineError(
                self.NAME, "Expected socialfetch_platform 'x', 'linkedin' or 'instagram'"
            )

        async with httpx.AsyncClient(timeout=opts.timeout_s) as client:
            response = await client.get(
                f"https://api.socialfetch.dev{path}",
                params=params,
                headers={"x-api-key": self.api_key},
            )
        if response.status_code == 402:
            raise SearchEngineError(self.NAME, "HTTP 402: insufficient_credits")
        if response.is_error:
            raise SearchEngineError(self.NAME, f"HTTP {response.status_code}")

        payload = response.json()
        credits = payload.get("meta", {}).get("creditsCharged")
        if type(credits) is int and credits >= 0:
            self.credits_charged = credits

        posts = payload["data"][field]
        if not isinstance(posts, list):
            raise SearchEngineError(self.NAME, f"Expected data.{field} to be a list")
        hits = []
        for post in posts:
            url = post.get("url") if isinstance(post, dict) else None
            if not isinstance(url, str) or not url.startswith("https://"):
                continue
            profile = post.get("owner" if platform == "instagram" else "author")
            if not isinstance(profile, dict):  # one odd post must not lose the whole page
                profile = {}
            name = profile.get("displayName") or profile.get("name")
            handle = profile.get("handle")
            author = f"@{handle}" if handle else name
            date = parse_date(post.get("publishedAt" if platform == "linkedin" else "createdAt"))
            text = post.get("caption" if platform == "instagram" else "text") or ""
            hits.append(
                SearchHit(
                    url=url,
                    title=post.get("title") or name or author or text[:100] or url,
                    snippet=" · ".join(filter(None, (author, date, text))),
                    published_at=date,
                    raw=post,
                )
            )
            if len(hits) == opts.count:
                break
        return hits
