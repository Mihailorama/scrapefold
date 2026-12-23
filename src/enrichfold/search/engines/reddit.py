"""Explicit Reddit post and comment search via Monid (SCRAPEFOLD-77)."""

from __future__ import annotations

import os
import re
from html import unescape

from enrichfold.monid import MonidClient, MonidResponse
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit


def _receipt(result: MonidResponse) -> dict[str, str | None]:
    return {
        "run_id": result.run_id,
        "cost_usd": str(result.cost_usd) if result.cost_usd is not None else None,
    }


def _text(content: str) -> str:
    return unescape(re.sub(r"<[^>]*>", " ", content)).strip()


class RedditSearchEngine(SearchEngine):
    NAME = "reddit"

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("MONID_API_KEY", "").strip())

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        scope = opts.extra.get("reddit_subreddit", "")
        groups = [s.strip().removeprefix("r/") for s in scope.split(",")] if scope else []
        if any(not re.fullmatch(r"[a-zA-Z0-9_]{1,21}", name) for name in groups):
            raise SearchEngineError(self.NAME, "Expected comma-separated subreddit names")
        if not self.api_key:
            raise SearchEngineError(self.NAME, "Set MONID_API_KEY for Reddit search")
        if opts.count < 1:
            raise ValueError("Expected a positive Reddit count")
        client = MonidClient(self.api_key)
        cap = opts.extra.get("monid_max_cost_usd", 0.00015)
        if groups:
            query += " (" + " OR ".join(f"subreddit:{name}" for name in groups) + ")"
        listing = await client.run(
            "litescrape",
            "/reddit/search",
            {"q": query, "limit": min(opts.count, 100)},
            max_cost_usd=cap,
            timeout_s=opts.timeout_s,
        )
        hits = []
        seen = set()
        allowed = {name.lower() for name in groups}
        for post in listing.data["posts"]:
            url = post.get("link") or ""
            match = re.fullmatch(
                r"https://(?:www\.)?reddit\.com/r/(\w+)/comments/([a-z0-9]+)(?:/[^?#]*)?", url
            )
            if not match or match[2] in seen or (allowed and match[1].lower() not in allowed):
                continue
            seen.add(match[2])
            thread = await client.run(
                "litescrape",
                "/reddit/post",
                {"url": url, "limit": 3},
                max_cost_usd=cap,
                timeout_s=opts.timeout_s,
            )
            comments = [
                _text(c["content_html"])
                for c in thread.data.get("comments") or []
                if c.get("content_html")
            ][:3]
            lines = [_text(post.get("content_html") or ""), *(f"Comment: {c}" for c in comments)]
            hits.append(
                SearchHit(
                    url=url,
                    title=post["title"],
                    snippet="\n".join(filter(None, lines)),
                    raw={
                        "comments": comments,
                        "search": _receipt(listing),
                        "thread": _receipt(thread),
                    },
                )
            )
            if len(hits) >= opts.count:
                break
        return hits
