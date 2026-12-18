"""Opt-in topic search using Reddit's public JSON listings (SCRAPEFOLD-68)."""

from __future__ import annotations

import re
from typing import Any

import httpx

from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit

_ORIGIN = "https://www.reddit.com"


def _children(listing: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [item["data"] for item in listing["data"]["children"] if item["kind"] == kind]


class RedditSearchEngine(SearchEngine):
    NAME = "reddit"
    REQUIRES_API_KEY = False

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        scope = opts.extra.get("reddit_subreddit", "")
        groups = [s.strip().removeprefix("r/") for s in scope.split(",")] if scope else []
        if any(not re.fullmatch(r"[a-zA-Z0-9_]{1,21}", name) for name in groups):
            raise SearchEngineError(self.NAME, "Expected comma-separated subreddit names")
        path = f"/r/{'+'.join(groups)}" if groups else ""
        params: dict[str, str | int] = {"q": query, "limit": min(opts.count, 100), "raw_json": 1}
        if groups:
            params["restrict_sr"] = "on"
        hits = []
        async with httpx.AsyncClient(
            base_url=_ORIGIN,
            headers={
                "User-Agent": "linux:scrapefold:0.20.1 (https://github.com/Mihailorama/scrapefold)"
            },
            timeout=opts.timeout_s,
        ) as client:
            response = await client.get(f"{path}/search.json", params=params)
            if response.status_code != 200:
                raise SearchEngineError(
                    self.NAME, f"Reddit search returned HTTP {response.status_code}"
                )
            posts = _children(response.json(), "t3")
            for post in posts[: opts.count]:
                thread = post["id"]
                if not re.fullmatch("[a-z0-9]+", thread):
                    continue
                reply = await client.get(
                    f"/comments/{thread}.json",
                    params={"sort": "top", "depth": 1, "limit": 3, "raw_json": 1},
                )
                comments = []
                if reply.status_code == 200:
                    comments = [
                        c["body"]
                        for c in _children(reply.json()[1], "t1")
                        if c.get("body") not in (None, "", "[removed]", "[deleted]")
                    ][:3]
                elif reply.status_code not in (403, 404):
                    raise SearchEngineError(
                        self.NAME, f"Reddit comments returned HTTP {reply.status_code}"
                    )
                lines = [post.get("selftext") or "", *(f"Top comment: {c}" for c in comments)]
                if reply.status_code != 200:
                    lines.append(f"Comments unavailable (HTTP {reply.status_code})")
                hits.append(
                    SearchHit(
                        url=_ORIGIN + post["permalink"],
                        title=post["title"],
                        snippet="\n".join(filter(None, lines)),
                        raw={"comments": comments},
                    )
                )
        return hits
