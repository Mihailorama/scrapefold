"""Trimmed https://www.socialfetch.dev/openapi.json examples checked 2027-01-02.

GET /v1/twitter/search: results, empty, 401 and 402. GET /v1/linkedin/posts/search:
found. GET /v2/instagram/reels/search: sample. Text and captions are shortened.
All mapped fields are documented, including the nullable Instagram owner.
The null URL, duplicate tweet and echoed error message exercise edge cases.
"""

import json

import pytest
from pytest_httpx import HTTPXMock

from enrichfold import cli
from enrichfold.search import SearchEngineError, SearchOptions, get_search_engine, search
from enrichfold.search.api import _default_engines


async def test_x_first_page(httpx_mock: HTTPXMock) -> None:
    tweet = {
        "url": "https://x.com/azraphbelzie/status/2098147324304273829",
        "author": {"handle": "azraphbelzie", "displayName": "Azraphbelzie"},
        "createdAt": "2026-09-10T20:31:18.000Z",
        "text": "@Necro_Ch_ NASA did nothing wrong !",
    }
    httpx_mock.add_response(
        method="GET",
        url="https://api.socialfetch.dev/v1/twitter/search?query=NASA&limit=1",
        json={
            "data": {"tweets": [{"url": None}, tweet, tweet]},
            "meta": {"creditsCharged": 2},
        },
    )
    engine = get_search_engine("socialfetch")(api_key="test")
    (hit,) = await engine.search("NASA", SearchOptions(count=1, timeout_s=7))
    (request,) = httpx_mock.get_requests()
    assert request.headers["x-api-key"] == "test"
    assert request.extensions["timeout"]["read"] == 7
    assert hit.url == tweet["url"] and hit.raw == tweet
    assert hit.title == "Azraphbelzie" and hit.published_at == "2026-09-10"
    assert hit.snippet == f"@azraphbelzie · 2026-09-10 · {tweet['text']}"
    assert engine.credits_charged == 2


async def test_linkedin(httpx_mock: HTTPXMock) -> None:
    post = {
        "url": "https://www.linkedin.com/posts/aagupta_what-you-need-to-know-ai-agents-activity-7354600338621906944-RvXR",
        "author": {"name": "Aakash Gupta"},
        "publishedAt": "2025-07-25T19:56:02.566Z",
        "title": None,
        "text": "There's way too much hype about AI agents.",
    }
    httpx_mock.add_response(
        method="GET",
        url="https://api.socialfetch.dev/v1/linkedin/posts/search?query=ai+agents",
        json={"data": {"posts": [post]}, "meta": {"creditsCharged": 5}},
    )
    engine = get_search_engine("socialfetch")(api_key="test")
    opts = SearchOptions(extra={"socialfetch_platform": "linkedin"})
    (hit,) = await engine.search("ai agents", opts)
    assert hit.url == post["url"] and hit.raw == post
    assert hit.title == "Aakash Gupta" and hit.published_at == "2025-07-25"
    assert hit.snippet == f"Aakash Gupta · 2025-07-25 · {post['text']}"
    assert engine.credits_charged == 5


async def test_reels_without_country_surcharge(httpx_mock: HTTPXMock) -> None:
    reel = {
        "url": "https://www.instagram.com/reel/DPyh8XCjt7d/",
        "owner": {"handle": "brewhaus.coffee", "displayName": "Brew Haus Coffee"},
        "createdAt": "2025-10-14T12:26:41.000Z",
        "caption": "Caffeine ☕️🤎",
    }
    httpx_mock.add_response(
        method="GET",
        url="https://api.socialfetch.dev/v2/instagram/reels/search?query=coffee",
        json={"data": {"media": [reel]}, "meta": {"creditsCharged": 1}},
    )
    engine = get_search_engine("socialfetch")(api_key="test")
    opts = SearchOptions(country="us", extra={"socialfetch_platform": "instagram"})
    (hit,) = await engine.search("coffee", opts)
    assert hit.url == reel["url"] and hit.raw == reel
    assert hit.title == "Brew Haus Coffee" and hit.published_at == "2025-10-14"
    assert hit.snippet == f"@brewhaus.coffee · 2025-10-14 · {reel['caption']}"
    assert engine.credits_charged == 1


def test_opt_in_and_empty_receipt(monkeypatch, capsys, httpx_mock: HTTPXMock) -> None:
    monkeypatch.setenv("SOCIALFETCH_API_KEY", "test")
    assert "socialfetch" not in {engine.NAME for engine in _default_engines()}
    with pytest.raises(SystemExit):
        cli.main(["doctor", "--json"])
    assert "socialfetch" in json.loads(capsys.readouterr().out)["engines_ready"]

    httpx_mock.add_response(
        json={"data": {"tweets": [], "people": []}, "meta": {"creditsCharged": 2}}
    )
    with pytest.raises(SystemExit) as exit_:
        cli.main(["search", "snow", "--engine", "socialfetch", "--json"])
    assert exit_.value.code == 0
    output = json.loads(capsys.readouterr().out)
    assert output["results"] == []
    (stat,) = output["engines"]
    assert stat["ok"] and stat["results"] == 0
    assert stat["credits_charged"] == 2 and stat["cost_units"] is None


async def test_zero_and_missing_receipts(httpx_mock: HTTPXMock) -> None:
    engine = get_search_engine("socialfetch")(api_key="test")
    # Schema boundary cases for a reused engine, separate from the priced examples.
    for meta, expected in [({"creditsCharged": 0}, 0), ({}, None)]:
        httpx_mock.add_response(json={"data": {"tweets": []}, "meta": meta})
        assert await engine.search("snow") == []
        assert engine.credits_charged == expected


async def test_missing_key_and_invalid_options(monkeypatch, httpx_mock: HTTPXMock) -> None:
    monkeypatch.delenv("SOCIALFETCH_API_KEY", raising=False)
    engine = get_search_engine("socialfetch")()
    assert not engine.is_available()
    with pytest.raises(SearchEngineError, match="SOCIALFETCH_API_KEY"):
        await engine.search("snow")
    engine = get_search_engine("socialfetch")(api_key="test")
    with pytest.raises(SearchEngineError, match="socialfetch_platform"):
        await engine.search("snow", SearchOptions(extra={"socialfetch_platform": "unknown"}))
    with pytest.raises(SearchEngineError, match="query"):
        await engine.search(" ")
    assert not httpx_mock.get_requests()


@pytest.mark.parametrize("status,code", [(401, "unauthorized"), (402, "insufficient_credits")])
async def test_http_errors(status, code, monkeypatch, httpx_mock, caplog):
    monkeypatch.setenv("SOCIALFETCH_API_KEY", "sentinel")
    httpx_mock.add_response(
        status_code=status, json={"error": {"code": code, "message": "sentinel"}}
    )
    with pytest.raises(SearchEngineError, match=f"HTTP {status}") as err:
        await search("snow", SearchOptions(engines=("socialfetch",)))
    assert err.value.engine == "socialfetch"
    if status == 402:
        assert code in str(err.value)
    assert "sentinel" not in str(err.value) + caplog.text


async def test_odd_author_keeps_the_page(httpx_mock: HTTPXMock) -> None:
    url = "https://x.com/a/status/1"
    tweets = [{"url": url, "author": "a", "text": "hello"}]
    httpx_mock.add_response(json={"data": {"tweets": tweets}, "meta": {"creditsCharged": 2}})
    (hit,) = await get_search_engine("socialfetch")(api_key="test").search("q", SearchOptions())
    assert (hit.url, hit.title) == (url, "hello")
