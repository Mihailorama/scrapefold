"""Offline HTTP contracts for Octen, Perplexity Search and Firecrawl Search (SCRAPEFOLD-104).

Payload shapes follow the vendors' API references read on 2026-12-30.
"""

from __future__ import annotations

import json

import pytest
from pytest_httpx import HTTPXMock

from enrichfold.search.api import _default_engines
from enrichfold.search.engines import get_search_engine
from enrichfold.search.engines.base import SearchEngineError
from enrichfold.search.options import SearchOptions

URL = "https://a.test"
OPTS = SearchOptions(count=200, language="ES", country="es")


@pytest.mark.parametrize(
    ("name", "endpoint", "row", "wrap", "sent", "date"),
    [
        (
            "octen",
            "https://api.octen.ai/search",
            {"url": URL, "title": "A", "highlight": "text", "time_published": "2026-02-04T10:00Z"},
            lambda rows: {"code": 0, "msg": "success", "data": {"results": rows}},
            {
                "query": "q",
                "count": 100,
                "language": ["es"],
                "user_location": {"type": "approximate", "country": "ES"},
            },
            "2026-02-04",
        ),
        (
            "perplexity",
            "https://api.perplexity.ai/search",
            {"url": URL, "title": "A", "snippet": "text", "date": "2026-02-04"},
            lambda rows: {"results": rows, "id": "1"},
            {
                "query": "q",
                "max_results": 20,
                "search_type": "fast",
                "search_language_filter": ["es"],
                "country": "ES",
            },
            "2026-02-04",
        ),
        (
            "firecrawl",
            "https://api.firecrawl.dev/v2/search",
            {"url": URL, "title": "A", "description": "text"},
            lambda rows: {"success": True, "data": {"web": rows}},
            {"query": "q", "limit": 100, "country": "ES"},
            None,
        ),
    ],
)
async def test_request_and_results(
    httpx_mock: HTTPXMock, name, endpoint, row, wrap, sent, date
) -> None:
    httpx_mock.add_response(method="POST", url=endpoint, json=wrap([row, {"title": "no url"}]))
    (hit,) = await get_search_engine(name)("secret").search("q", OPTS)
    assert (hit.url, hit.title, hit.snippet, hit.engine) == (URL, "A", "text", name)
    assert hit.published_at == date
    request = httpx_mock.get_requests()[0]
    assert json.loads(request.content) == sent
    assert "secret" in (request.headers.get("x-api-key") or request.headers["authorization"])


@pytest.mark.parametrize("name", ["octen", "perplexity", "firecrawl"])
async def test_http_error_keeps_status_and_body(httpx_mock: HTTPXMock, name) -> None:
    httpx_mock.add_response(status_code=403, text="insufficient balance")
    with pytest.raises(SearchEngineError, match="HTTP 403: insufficient balance"):
        await get_search_engine(name)("secret").search("q")


async def test_octen_business_error_is_not_an_empty_result(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"code": 429, "msg": "rate limited"})
    with pytest.raises(SearchEngineError, match="Octen error 429: rate limited"):
        await get_search_engine("octen")("k").search("q")


@pytest.mark.parametrize(("kind", "cost"), [(None, 0.001), ("web", 0.005)])
async def test_perplexity_cost_follows_search_type(httpx_mock: HTTPXMock, kind, cost) -> None:
    httpx_mock.add_response(json={"results": []})
    engine = get_search_engine("perplexity")("k")
    extra = {"perplexity_search_type": kind} if kind else {}
    await engine.search("q", SearchOptions(extra=extra))
    assert engine.reported_cost_usd == cost


def test_answer_and_fetch_keys_do_not_add_paid_searches(monkeypatch) -> None:
    for key in ("PERPLEXITY_API_KEY", "FIRECRAWL_API_KEY", "OCTEN_API_KEY"):
        monkeypatch.setenv(key, "k")
    names = {e.NAME for e in _default_engines()}
    assert "octen" in names
    assert not {"perplexity", "firecrawl"} & names
