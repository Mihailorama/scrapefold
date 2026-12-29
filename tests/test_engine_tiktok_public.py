"""Small logged-out user-detail fixtures for SCRAPEFOLD-29."""

import json
from datetime import datetime

import pytest
from pytest_httpx import HTTPXMock

from scrapefold import Policy, Profile, ScrapeOptions, scrape
from scrapefold.engines.base import EngineError
from scrapefold.engines.tiktok_public import TikTokPublicEngine

_URL = "https://www.tiktok.com/@club"


def _page(handle: str = "club", count: object = 0, private: bool = False) -> str:
    info = {
        "user": {
            "uniqueId": handle,
            "privateAccount": private,
            "nickname": "Club",
            "signature": "Our page",
            "verified": False,
            "avatarMedium": "https://example.org/club",
        },
        "stats": {
            "followerCount": count,
            "followingCount": 13,
            "videoCount": 7,
            "heartCount": 42,
            "diggCount": 99,
        },
    }
    scope = {
        "webapp.user-detail": {"statusCode": 0, "userInfo": info},
        "webapp.recommend": {"followerCount": 999},
    }
    payload = json.dumps({"__DEFAULT_SCOPE__": scope})
    return f'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{payload}</script>'


async def test_logged_out_ladder(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=_URL, text=_page())
    result = await scrape(
        _URL + "/?lang=en",
        ScrapeOptions(
            extra={"policy": Policy(paid_allowed=False)}, cookies={"ignore": "me"}, timeout_s=6
        ),
    )
    assert result.engine == "tiktok_public" and result.cost_usd == 0
    p = result.social
    assert isinstance(p, Profile) and (p.handle, p.followers) == ("club", 0)
    assert (p.name, p.bio, p.verified, p.url) == ("Club", "Our page", False, _URL)
    assert (p.following, p.posts_count, p.like_count) == (13, 7, 42)
    assert p.avatar_url == "https://example.org/club"
    assert p.followers_as_of
    assert p.followers_source == _URL and datetime.fromisoformat(p.followers_as_of).tzinfo
    assert p.followers_as_of in result.markdown and _URL in result.text
    request = httpx_mock.get_request()
    assert request and "cookie" not in request.headers
    assert request.extensions["timeout"]["read"] <= 6


@pytest.mark.parametrize(
    "html",
    [
        "<title>Verify</title>",
        _page("other"),
        _page(private=True),
        _page(count=-1),
        _page(count=True),
        _page(count=None),
        _page() + _page("other"),
    ],
)
async def test_no_guessing(httpx_mock: HTTPXMock, html: str) -> None:
    httpx_mock.add_response(text=html)
    with pytest.raises(EngineError):
        await TikTokPublicEngine().scrape(_URL)


@pytest.mark.parametrize("status", [302, 403, 429])
async def test_no_redirect_or_retry(httpx_mock: HTTPXMock, status: int) -> None:
    httpx_mock.add_response(status_code=status, headers={"Location": _URL}, text=_page())
    with pytest.raises(EngineError):
        await TikTokPublicEngine().scrape(_URL)
    assert len(httpx_mock.get_requests()) == 1
