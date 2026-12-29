import json

import pytest

from enrichfold.search import SearchOptions
from enrichfold.search.api import _default_engines
from enrichfold.search.engines.dataforseo_search import (
    DataForSEOSearchEngine,
    DataForSEOStandardSearchEngine,
)
from enrichfold.search.engines.google_search import GoogleSearchEngine
from enrichfold.search.engines.searchapi_search import SearchApiSearchEngine

GOOGLE_KEYS = (
    "SERPER_API_KEY",
    "SCRAPINGDOG_API_KEY",
    "DATAFORSEO_LOGIN",
    "DATAFORSEO_USERNAME",
    "DATAFORSEO_PASSWORD",
    "BRIGHTDATA_API_KEY",
    "BRIGHTDATA_SERP_ZONE",
    "SEARCHAPI_API_KEY",
    "SERPAPI_API_KEY",
    "SERAPI_API_KEY",
)


@pytest.fixture
def no_google_keys(monkeypatch):
    for k in GOOGLE_KEYS:
        monkeypatch.delenv(k, raising=False)


def _dfs_reply(status=20000, items=()):
    return {
        "tasks": [
            {
                "id": "t1",
                "status_code": status,
                "status_message": "x",
                "result": [{"items": list(items)}],
            }
        ]
    }


async def test_dataforseo_live_search(httpx_mock):
    httpx_mock.add_response(
        url="https://api.dataforseo.com/v3/serp/google/organic/live/regular",
        json=_dfs_reply(
            items=[
                {
                    "type": "organic",
                    "url": "https://a.es",
                    "title": "A",
                    "description": "d",
                    "timestamp": "2026-02-04 12:01:00 +00:00",
                },
                {"type": "people_also_ask"},
            ]
        ),
    )
    hits = await DataForSEOSearchEngine("l", "p").search("q", SearchOptions(count=5, language="es"))
    assert [(h.url, h.snippet, h.engine) for h in hits] == [("https://a.es", "d", "dataforseo")]
    assert hits[0].published_at == "2026-02-04"
    req = httpx_mock.get_request()
    assert req.headers["Authorization"].startswith("Basic ")
    assert json.loads(req.content) == [
        {"keyword": "q", "language_code": "es", "depth": 10, "location_code": 2840}
    ]


async def test_dataforseo_standard_search_polls(httpx_mock, monkeypatch):
    monkeypatch.setattr(DataForSEOStandardSearchEngine, "POLL_S", 0)
    base = "https://api.dataforseo.com/v3/serp/google/organic"
    httpx_mock.add_response(url=f"{base}/task_post", json=_dfs_reply(status=20100))
    httpx_mock.add_response(url=f"{base}/task_get/regular/t1", json=_dfs_reply(status=40602))
    httpx_mock.add_response(
        url=f"{base}/task_get/regular/t1",
        json=_dfs_reply(items=[{"type": "organic", "url": "https://b.es", "date": "2026-02-04"}]),
    )
    hits = await DataForSEOStandardSearchEngine("l", "p").search("q")
    assert [h.url for h in hits] == ["https://b.es"]
    assert hits[0].published_at == "2026-02-04"


async def test_searchapi(httpx_mock):
    httpx_mock.add_response(
        json={"organic_results": [{"link": "https://c.es", "title": "C", "snippet": "s"}]}
    )
    hits = await SearchApiSearchEngine("k").search("q", SearchOptions(country="es"))
    assert [(h.url, h.engine) for h in hits] == [("https://c.es", "searchapi")]
    req = httpx_mock.get_request()
    assert req.headers["Authorization"] == "Bearer k"
    assert req.url.params["engine"] == "google" and req.url.params["gl"] == "es"


async def test_google_search_falls_back_to_next_provider(httpx_mock, monkeypatch, no_google_keys):
    monkeypatch.setenv("DATAFORSEO_LOGIN", "l")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "p")
    monkeypatch.setenv("SEARCHAPI_API_KEY", "k")
    httpx_mock.add_response(
        url="https://api.dataforseo.com/v3/serp/google/organic/live/regular",
        status_code=500,
    )
    httpx_mock.add_response(
        json={"organic_results": [{"link": "https://c.es", "date": "2026-02-04"}]}
    )
    hits = await GoogleSearchEngine().search("q")
    assert [(h.url, h.engine) for h in hits] == [("https://c.es", "searchapi")]
    assert hits[0].published_at == "2026-02-04"


def test_default_search_pays_google_once(monkeypatch, no_google_keys):
    monkeypatch.setenv("SERPER_API_KEY", "a")
    monkeypatch.setenv("SEARCHAPI_API_KEY", "b")
    monkeypatch.setenv("SERPAPI_API_KEY", "c")
    names = [e.NAME for e in _default_engines()]
    assert "google" in names
    assert not {
        "serper",
        "searchapi",
        "dataforseo_standard",
        "serpapi_bing",
        "serpapi_yandex",
    } & set(names)


def test_google_unavailable_without_keys(no_google_keys):
    assert not GoogleSearchEngine().is_available()
