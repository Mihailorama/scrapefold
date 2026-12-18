"""Tests for LurkAPIEngine (offline, pytest-httpx). Contract: engines/lurkapi.py docstring."""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from scrapefold.engines.lurkapi import LurkAPIEngine, _lurk_route
from scrapefold.options import ScrapeOptions
from scrapefold.social import Profile, platform_kind


@pytest.mark.parametrize(
    ("url", "endpoint", "params"),
    [
        (
            "https://www.tiktok.com/@a/video/1",
            "/v2/tiktok/video",
            {"url": "https://www.tiktok.com/@a/video/1"},
        ),
        ("https://www.instagram.com/nike/", "/v1/instagram/profile", {"username": "nike"}),
        (
            "https://www.reddit.com/r/x/comments/abc/t/",
            "/v1/reddit/post/comments",
            {"url": "https://www.reddit.com/r/x/comments/abc/t/"},
        ),
        ("https://x.com/nasa", "/v1/twitter/profile", {"handle": "nasa"}),
        *(
            (u, e, {"url": u})
            for u, e in [
                ("https://www.linkedin.com/company/hubspot/", "/v1/linkedin/company"),
                ("https://www.linkedin.com/in/williamhgates", "/v1/linkedin/profile"),
                ("https://www.linkedin.com/jobs/view/4415336738", "/v1/linkedin/job"),
            ]
        ),
        (
            "https://www.linkedin.com/company/hubspot/posts/?feedView=all",
            "/v1/linkedin/company/posts",
            {"url": "https://www.linkedin.com/company/hubspot/"},
        ),
    ],
)
def test_routes(url: str, endpoint: str, params: dict[str, str]) -> None:
    assert _lurk_route(url) == (endpoint, params)


def test_dotted_linkedin_company_slug_is_refused() -> None:
    with pytest.raises(ValueError, match="dot"):
        _lurk_route("https://www.linkedin.com/company/outsponsor.com/")


async def test_instagram_profile_envelope(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url="https://api.lurkapi.com/v1/instagram/profile?username=nike",
        match_headers={"x-api-key": "lk_live_test", "User-Agent": "scrapefold"},
        json={
            "success": True,
            "credits_remaining": 99,
            "credits_charged": 1,
            "data": {"username": "nike", "full_name": "Nike", "follower_count": 290800000},
        },
    )
    result = await LurkAPIEngine(api_key="lk_live_test").scrape("https://www.instagram.com/nike/")

    assert result.engine == "lurkapi"
    assert result.meta["lurkapi_endpoint"] == "/v1/instagram/profile"
    assert isinstance(result.social, Profile)
    assert (result.social.platform, result.social.handle, result.social.followers) == (
        "instagram",
        "nike",
        290800000,
    )


async def test_forced_endpoint_uses_lurkapi_prefix(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url="https://api.lurkapi.com/v1/threads/post?url=https%3A%2F%2Fwww.threads.net%2Fp%2F1",
        json={"success": True, "text": "hi"},
    )
    opts = ScrapeOptions(extra={"lurkapi_endpoint": "/v1/threads/post"})
    await LurkAPIEngine(api_key="k").scrape("https://www.threads.net/p/1", opts)


def test_missing_key_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LURKAPI_API_KEY", raising=False)
    assert LurkAPIEngine().is_available() is False


def test_platform_kind_skips_any_version() -> None:
    assert platform_kind("/v2/tiktok/video") == ("tiktok", "post")
    assert platform_kind("/v3/tiktok/profile/videos") == ("tiktok", "profile")


def test_tiktok_nested_stats_and_user() -> None:
    from scrapefold.social import Post, normalize_social

    prof = normalize_social(
        {"success": True, "user": {"uniqueId": "khaby.lame"}, "stats": {"followerCount": 5}},
        platform="tiktok",
        kind="profile",
    )
    assert isinstance(prof, Profile)
    assert (prof.handle, prof.followers) == ("khaby.lame", 5)
    assert "stats" in prof.raw and "followerCount" not in prof.raw

    post = normalize_social(
        {"id": "1", "desc": "hi", "author": {"uniqueId": "a"}, "stats": {"playCount": 9}},
        platform="tiktok",
        kind="post",
    )
    assert isinstance(post, Post)
    assert (post.text, post.view_count, post.author.handle) == ("hi", 9, "a")


def test_nested_counts_and_reddit_post() -> None:
    from scrapefold.social import Post, normalize_social

    tweet = normalize_social(
        {"id": "1", "text": "t", "counts": {"likes": 3, "retweets": 2, "views": 7}},
        platform="twitter",
        kind="post",
    )
    assert isinstance(tweet, Post)
    assert (tweet.like_count, tweet.share_count, tweet.view_count) == (3, 2, 7)

    yt = normalize_social({"id": "v", "viewCountInt": 9, "likeCountInt": 4}, kind="post")
    assert isinstance(yt, Post)
    assert (yt.view_count, yt.like_count) == (9, 4)

    rd = normalize_social(
        {
            "post": {"id": "p", "title": "T", "selftext": "body", "ups": 5, "num_comments": 2},
            "comments": [{"id": "c", "body": "x"}],
        },
        platform="reddit",
        kind="post",
    )
    assert isinstance(rd, Post)
    assert (rd.id, rd.text, rd.like_count, rd.comment_count) == ("p", "body", 5, 2)
