"""Logged-out TikTok profile HTML. GET /@handle from the URL, timeout from timeout_s."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import UTC, datetime

import httpx
from bs4 import BeautifulSoup

from scrapefold.engines.base import EngineCapabilities, EngineError, ScrapeEngine
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult
from scrapefold.social import Profile, follower_result, normalize_social, profile_path


class TikTokPublicEngine(ScrapeEngine):
    NAME = "tiktok_public"
    CAPABILITIES = EngineCapabilities(requires_api_key=False, site_classified=True)
    SUPPORTED_OPTIONS = frozenset({"timeout_s"})

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        path = profile_path(url, "tiktok.com")
        if not re.fullmatch(r"/@[A-Za-z0-9_.]{1,24}", path):
            raise EngineError(self.NAME, "expected a TikTok profile URL")
        source = f"https://www.tiktok.com{path}"
        async with httpx.AsyncClient(timeout=opts.timeout_s) as client:
            response = await client.get(source)
        response.raise_for_status()
        scripts = BeautifulSoup(response.text, "html.parser").find_all(
            "script", id="__UNIVERSAL_DATA_FOR_REHYDRATION__"
        )
        if len(scripts) != 1:
            raise EngineError(self.NAME, "missing or ambiguous TikTok rehydration data")
        detail = json.loads(scripts[0].get_text())["__DEFAULT_SCOPE__"]["webapp.user-detail"]
        info = detail["userInfo"]
        user = info["user"]
        if detail.get("statusCode", 0) != 0 or user.get("privateAccount", False) is not False:
            raise EngineError(self.NAME, "profile unavailable or private")
        if user["uniqueId"].lower() != path[2:].lower():
            raise EngineError(self.NAME, "TikTok account mismatch")
        fields = (
            "uniqueId",
            "nickname",
            "signature",
            "verified",
            "avatarLarger",
            "avatarMedium",
            "avatarThumb",
        )
        payload = {"user": {k: user[k] for k in fields if k in user}, "stats": info["stats"]}
        profile = normalize_social(payload, platform="tiktok", kind="profile")
        if not isinstance(profile, Profile):
            raise EngineError(self.NAME, "invalid TikTok profile")
        # Keep the uncoerced count for strict validation in follower_result.
        profile = replace(
            profile,
            url=source,
            followers=info["stats"]["followerCount"],
            followers_source=source,
            followers_as_of=datetime.now(UTC).isoformat(),
        )
        return follower_result(self.NAME, url, [profile])
