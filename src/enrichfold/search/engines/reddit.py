"""Explicit Reddit post and comment search via Monid or OAuth (SCRAPEFOLD-77, SCRAPEFOLD-68)."""

from __future__ import annotations

import os
import re
from html import unescape
from typing import Any

import httpx

from enrichfold.monid import MonidClient, MonidResponse
from enrichfold.search.dates import parse_date, unix_date
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit

_ORIGIN = "https://www.reddit.com"


def _children(listing: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [item["data"] for item in listing["data"]["children"] if item["kind"] == kind]


def _check(status: int) -> None:
    if status != 200:
        hint = ". Set or check REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET" if status == 403 else ""
        raise SearchEngineError("reddit", f"Reddit returned HTTP {status}{hint}")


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

        self.client_id = os.getenv("REDDIT_CLIENT_ID", "").strip()
        self.secret = os.getenv("REDDIT_CLIENT_SECRET", "").strip()

    def is_available(self) -> bool:
        return bool(self.api_key or (self.client_id and self.secret))

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        scope = opts.extra.get("reddit_subreddit", "")
        groups = [s.strip().removeprefix("r/") for s in scope.split(",")] if scope else []
        if any(not re.fullmatch(r"[a-zA-Z0-9_]{1,21}", name) for name in groups):
            raise SearchEngineError(self.NAME, "Expected comma-separated subreddit names")
        if not self.is_available():
            raise SearchEngineError(
                self.NAME, "Set MONID_API_KEY or both REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET"
            )
        if opts.count < 1:
            raise ValueError("Expected a positive Reddit count")
        if not self.api_key:
            return await self._oauth(query, groups, opts)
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
        cost = listing.cost_usd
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
            cost = (
                cost + thread.cost_usd if cost is not None and thread.cost_usd is not None else None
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
                    published_at=parse_date(post.get("created_at") or post.get("published_at"))
                    or unix_date(post.get("created_utc")),
                    raw={
                        "comments": comments,
                        "search": _receipt(listing),
                        "thread": _receipt(thread),
                    },
                )
            )
            if len(hits) >= opts.count:
                break
        self._report_cost(cost)
        return hits

    async def _oauth(self, query: str, groups: list[str], opts: SearchOptions) -> list[SearchHit]:
        path = f"/r/{'+'.join(groups)}" if groups else ""
        params: dict[str, str | int] = {"q": query, "limit": min(opts.count, 100), "raw_json": 1}
        if groups:
            params["restrict_sr"] = "on"
        hits = []
        async with httpx.AsyncClient(
            base_url="https://oauth.reddit.com",
            headers={
                "User-Agent": "linux:scrapefold:0.22.0 (https://github.com/Mihailorama/scrapefold)"
            },
            timeout=opts.timeout_s,
        ) as client:
            token = await client.post(
                f"{_ORIGIN}/api/v1/access_token",
                auth=(self.client_id, self.secret),
                data={"grant_type": "client_credentials"},
            )
            _check(token.status_code)
            client.headers["Authorization"] = "Bearer " + token.json()["access_token"]
            response = await client.get(f"{path}/search", params=params)
            _check(response.status_code)
            posts = _children(response.json(), "t3")
            for post in posts[: opts.count]:
                thread = post["id"]
                if not re.fullmatch("[a-z0-9]+", thread):
                    continue
                reply = await client.get(
                    f"/comments/{thread}",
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
                        published_at=unix_date(post.get("created_utc")),
                        raw={"comments": comments},
                    )
                )
        return hits
