"""Public subscriber counts via YouTube Data API v3 channels.list.

Parameter          Source
id                 /channel/ID or 1-50 comma-separated channel IDs
forHandle          /@handle URL or @handle (exclusive with id)
part               statistics and snippet for profile fields and handle checks
maxResults         number of requested channels
X-Goog-Api-Key     api_key or YOUTUBE_API_KEY
timeout            ScrapeOptions.timeout_s (client side)

https://developers.google.com/youtube/v3/docs/channels/list
"""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime

import httpx

from scrapefold.engines.base import EngineCapabilities, EngineError, ScrapeEngine
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult
from scrapefold.social import Profile, follower_result, profile_path

_CHANNEL = re.compile(r"UC[A-Za-z0-9_-]{22}")
_API = "https://youtube.googleapis.com/youtube/v3/channels"


class YouTubeDataEngine(ScrapeEngine):
    NAME = "youtube_data"
    CAPABILITIES = EngineCapabilities(site_classified=True, avg_response_mb_estimate=0.1)
    SUPPORTED_OPTIONS = frozenset({"timeout_s"})

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("YOUTUBE_API_KEY"))

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        if not self.api_key:
            raise EngineError(self.NAME, "YOUTUBE_API_KEY required")
        target = url
        if "://" in url:
            path = profile_path(url, "youtube.com", "m.youtube.com")
            if path.startswith("/@"):
                target = path[1:]
            elif path.startswith("/channel/") and _CHANNEL.fullmatch(path[9:]):
                target = path[9:]
            else:
                raise EngineError(self.NAME, "expected a YouTube channel URL")
        handle = re.fullmatch(r"@[A-Za-z0-9_.-]{1,30}", target)
        ids = target.split(",")
        params = {
            "part": "statistics,snippet",
            "fields": "items(id,snippet(title,description,customUrl,thumbnails),statistics)",
            "maxResults": str(len(ids)),
        }
        if handle:
            params["forHandle"] = target
        elif (
            1 <= len(ids) <= 50
            and len(set(ids)) == len(ids)
            and all(_CHANNEL.fullmatch(i) for i in ids)
        ):
            params["id"] = target
        else:
            raise EngineError(self.NAME, "expected @handle or 1-50 distinct channel IDs")

        async with httpx.AsyncClient(timeout=opts.timeout_s) as client:
            response = await client.get(
                _API, params=params, headers={"X-Goog-Api-Key": self.api_key}
            )
        response.raise_for_status()
        data = response.json()
        items = data.get("items")
        if "error" in data or not isinstance(items, list) or len(items) != len(ids):
            raise EngineError(self.NAME, "incomplete or ambiguous YouTube response")
        if handle:
            if items[0]["snippet"]["customUrl"].lower() != target.lower():
                raise EngineError(self.NAME, "YouTube handle mismatch")
            ids = [items[0]["id"]]
        by_id = {item["id"]: item for item in items}
        if by_id.keys() != set(ids) or not all(_CHANNEL.fullmatch(i) for i in ids):
            raise EngineError(self.NAME, "YouTube channel mismatch")

        observed = datetime.now(UTC).isoformat()
        profiles = []
        for channel in ids:
            item = by_id[channel]
            stats = item["statistics"]
            if stats.get("hiddenSubscriberCount") is not False or not re.fullmatch(
                r"[0-9]+", stats.get("subscriberCount", "")
            ):
                raise EngineError(self.NAME, "hidden or invalid subscriber count")
            snippet = item.get("snippet", {})
            custom = snippet.get("customUrl", "")
            account = custom[1:] if custom.startswith("@") else channel
            thumbnails = snippet.get("thumbnails", {})
            avatar = next(
                (
                    thumbnails[size]["url"]
                    for size in ("high", "medium", "default")
                    if thumbnails.get(size, {}).get("url")
                ),
                None,
            )
            videos = stats.get("videoCount", "")
            profiles.append(
                Profile(
                    platform="youtube",
                    handle=target[1:] if handle else account,
                    name=snippet.get("title"),
                    bio=snippet.get("description"),
                    avatar_url=avatar,
                    posts_count=int(videos) if re.fullmatch(r"[0-9]+", videos) else None,
                    url=f"https://www.youtube.com/channel/{channel}",
                    followers=int(stats["subscriberCount"]),
                    followers_as_of=observed,
                    followers_source=f"{_API}?part=statistics&id={channel}",
                    raw=item,
                )
            )
        return follower_result(self.NAME, url, profiles)
