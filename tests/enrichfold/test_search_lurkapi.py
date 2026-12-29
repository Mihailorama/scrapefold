"""Offline fixtures based on the tweet and reel schemas at https://lurkapi.com/openapi.json."""

import json
from unittest.mock import patch

import httpx
import pytest
from pytest_httpx import HTTPXMock

from enrichfold import cli
from enrichfold.search import SearchEngineError, SearchOptions, get_search_engine, search
from enrichfold.search.api import _default_engines


def test_x_search_cli(monkeypatch, capsys, httpx_mock: HTTPXMock) -> None:
    monkeypatch.setenv("LURKAPI_API_KEY", "test")
    assert "lurkapi" not in {engine.NAME for engine in _default_engines()}
    tweet = {
        "url": "https://x.com/acme/status/123",
        "author": {"handle": "acme", "name": "Acme"},
        "created_at": "2026-12-19T11:45:51.000Z",
        "text": "First snow",
    }
    httpx_mock.add_response(
        method="GET",
        url="https://api.lurkapi.com/v1/twitter/search?query=first+snow",
        json={
            "success": True,
            "tweets": [{}, {"url": 42}, tweet, {"url": "https://x.com/b/status/2"}],
        },
    )
    with pytest.raises(SystemExit) as exit_:
        cli.main(["search", "first snow", "--engine", "lurkapi", "--count", "1", "--json"])
    assert exit_.value.code == 0
    (request,) = httpx_mock.get_requests()
    assert request.headers["x-api-key"] == "test"
    assert request.headers["user-agent"] == "scrapefold"
    output = json.loads(capsys.readouterr().out)
    (stat,) = output.pop("engines")
    assert stat["engine"] == "lurkapi" and stat["results"] == 1 and stat["cost_units"] is None
    assert output == {
        "query": "first snow",
        "results": [
            {
                "engine": "lurkapi",
                "engines": ["lurkapi"],
                "url": tweet["url"],
                "title": "Acme",
                "snippet": "@acme · 2026-12-19 · First snow",
                "published_at": "2026-12-19",
                "score": round(1 / 61, 6),
            }
        ],
    }


async def test_reels_keep_rank_and_nullable_fields(httpx_mock: HTTPXMock) -> None:
    reel = {
        "url": "https://www.instagram.com/reel/ABC/",
        "user": {"username": "acme", "full_name": "Acme"},
        "taken_at": 1798242900,
        "caption": "Snow day",
    }
    other = {
        "url": "https://www.instagram.com/reel/DEF/",
        "user": {"username": "ski"},
        "taken_at": None,
        "caption": None,
    }
    httpx_mock.add_response(
        method="GET",
        url="https://api.lurkapi.com/v2/instagram/reels/search?query=%23snow",
        json={"success": True, "reels": [reel, other, reel], "has_more": True},
    )
    opts = SearchOptions(count=2, extra={"lurkapi_platform": "instagram"})
    hits = await get_search_engine("lurkapi")(api_key="test").search("#snow", opts)
    assert [(h.url, h.title, h.snippet, h.rank) for h in hits] == [
        (reel["url"], "Acme", "@acme · 2026-12-25 · Snow day", 0),
        (other["url"], "@ski", "@ski", 1),
    ]
    assert hits[0].raw == reel
    assert [h.published_at for h in hits] == ["2026-12-25", None]


async def test_empty_page_and_timeout(httpx_mock: HTTPXMock) -> None:
    engine = get_search_engine("lurkapi")(api_key="test")
    httpx_mock.add_response(json={"success": True, "tweets": []})
    assert await engine.search("snow", SearchOptions(timeout_s=7)) == []
    (request,) = httpx_mock.get_requests()
    assert request.extensions["timeout"]["read"] == 7

    httpx_mock.add_exception(httpx.ReadTimeout("timed out"))
    with pytest.raises(SearchEngineError, match="timed out"):
        await engine.search("snow")


async def test_missing_key_and_invalid_platform(monkeypatch, httpx_mock: HTTPXMock) -> None:
    monkeypatch.delenv("LURKAPI_API_KEY", raising=False)
    engine = get_search_engine("lurkapi")()
    assert not engine.is_available()
    with pytest.raises(SearchEngineError, match="LURKAPI_API_KEY"):
        await engine.search("snow")
    with pytest.raises(SearchEngineError, match="lurkapi_platform"):
        await get_search_engine("lurkapi")(api_key="test").search(
            "snow", SearchOptions(extra={"lurkapi_platform": "unknown"})
        )
    assert not httpx_mock.get_requests()


@pytest.mark.parametrize("status", [401, 402, 429])
async def test_http_errors_preserve_status_without_body(status, monkeypatch, httpx_mock, caplog):
    monkeypatch.setenv("LURKAPI_API_KEY", "sentinel")
    httpx_mock.add_response(status_code=status, json={"error": "echoed sentinel"})
    with pytest.raises(SearchEngineError, match=f"HTTP {status}") as err:
        await search("snow", SearchOptions(engines=("lurkapi",)))
    assert err.value.engine == "lurkapi"
    assert "sentinel" not in str(err.value) + caplog.text


def test_env_file_and_engine_status(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.delenv("LURKAPI_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        cli.main(["list-engines", "--json"])
    rows = {r["name"]: r for r in json.loads(capsys.readouterr().out)}
    assert rows["lurkapi"]["requires_key"] and not rows["lurkapi"]["available"]

    env = tmp_path / "env"
    env.write_text("LURKAPI_API_KEY=test\n")
    env.chmod(0o600)
    monkeypatch.setenv("ENRICHFOLD_ENV_FILE", str(env))
    with patch.dict("os.environ"), pytest.raises(SystemExit):
        cli.main(["doctor", "--json"])
    assert "lurkapi" in json.loads(capsys.readouterr().out)["engines_ready"]
