"""Offline examples derived from Monid inspect, run and runs/get plus Litescrape Reddit."""

import json
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from enrichfold import Claim, Entity, Evidence, MonidClient, MonidProvider
from enrichfold.search import SearchOptions, search_detailed
from enrichfold.search.api import _default_engines

PRICE = {"type": "PER_CALL", "amount": {"value": 0.00015, "currency": "USD"}}
DONE = {
    "runId": "run1",
    "status": "COMPLETED",
    "output": {"name": "Example"},
    "providerResponse": {"httpStatus": 200},
    "billing": {"actualCost": {"value": 150, "unit": "MICRO_DOLLAR", "currency": "USD"}},
}


def inspect_response(mock, endpoint="/reddit/search", price=PRICE):
    mock.add_response(
        url="https://api.monid.ai/v1/inspect",
        method="POST",
        json={"endpoint": endpoint, "provider": "litescrape", "price": price},
    )


def test_research(httpx_mock):
    inspect_response(httpx_mock)
    httpx_mock.add_response(json=DONE)
    entity = Entity.company(domain="example.org")
    result = MonidProvider(
        "litescrape",
        "/reddit/search",
        lambda e: {"q": e.identifiers["domain"]},
        lambda e, d: [Claim("name", d["name"], Evidence("https://example.org", "2026-12-23", 1))],
        api_key="test",
    ).research(entity)
    assert result.metadata["cost_usd"] == "0.00015" and result.metadata["run_id"] == "run1"
    assert next(iter(result.claims)).value == "Example"
    inspect, run = httpx_mock.get_requests()
    assert inspect.headers["Authorization"] == run.headers["Authorization"] == "Bearer test"
    assert json.loads(run.content) == {
        "provider": "litescrape",
        "endpoint": "/reddit/search",
        "input": {"q": "example.org"},
    }


@pytest.mark.asyncio
async def test_poll(httpx_mock, monkeypatch):
    monkeypatch.setattr("enrichfold.monid.asyncio.sleep", AsyncMock())
    httpx_mock.add_response(json={"results": []})
    client = MonidClient("test")
    assert await client.discover("reddit") == {"results": []}
    inspect_response(httpx_mock)
    httpx_mock.add_response(status_code=202, json={"runId": "run1", "status": "READY"})
    httpx_mock.add_response(json={"runId": "run1", "status": "RUNNING"})
    httpx_mock.add_response(
        json={
            "runId": "run1",
            "status": "COMPLETED",
            "output": [],
            "cost": {"currency": "USD", "value": 0.00015},
        }
    )
    result = await client.run("litescrape", "/reddit/search", {}, max_cost_usd=0.00015)
    assert result.cost_usd == Decimal("0.00015")
    assert [(r.method, r.url.path) for r in httpx_mock.get_requests()] == [
        ("POST", "/v1/discover"),
        ("POST", "/v1/inspect"),
        ("POST", "/v1/run"),
        ("GET", "/v1/runs/run1"),
        ("GET", "/v1/runs/run1"),
    ]


@pytest.mark.asyncio
async def test_timeout_no_resubmit(httpx_mock):
    inspect_response(httpx_mock)
    httpx_mock.add_response(status_code=202, json={"runId": "run1", "status": "READY"})
    with pytest.raises(TimeoutError, match="runId=run1"):
        await MonidClient("test").run("litescrape", "/reddit/search", {}, timeout_s=0.3)
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "price",
    [
        None,
        {},
        dict(PRICE, type="PER_RESULT"),
        dict(PRICE, amount={"value": 0, "currency": "EUR"}),
        PRICE,
    ],
)
async def test_refuse(httpx_mock, price):
    inspect_response(httpx_mock, price=price)
    with pytest.raises(ValueError):
        await MonidClient("test").run("litescrape", "/reddit/search", {}, max_cost_usd=0.00014)
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data", [{"status": "BLOCKED"}, {"status": "FAILED"}, {"providerResponse": {"httpStatus": 404}}]
)
async def test_failure(httpx_mock, data):
    inspect_response(httpx_mock)
    httpx_mock.add_response(json={**DONE, **data})
    with pytest.raises(RuntimeError, match="run1"):
        await MonidClient("test").run("litescrape", "/reddit/search", {})


@pytest.mark.asyncio
async def test_reddit_search(httpx_mock, monkeypatch):
    monkeypatch.setenv("MONID_API_KEY", "test")
    monkeypatch.setenv("REDDIT_CLIENT_ID", "test")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "secret")
    assert not {"reddit", "sproutsdata"} & {e.NAME for e in _default_engines()}
    url = "https://www.reddit.com/r/Python/comments/a1/topic/"
    inspect_response(httpx_mock)
    httpx_mock.add_response(
        json=dict(
            DONE,
            output={
                "posts": [
                    {"link": url.replace("Python", "other")},
                    {"title": "News", "link": url, "created_at": "2026-02-04T12:00:00Z"},
                    {"link": url},
                ]
            },
        )
    )
    inspect_response(httpx_mock, "/reddit/post")
    httpx_mock.add_response(
        json=dict(DONE, runId="run2", output={"comments": [{"content_html": "<p>A &amp; B</p>"}]})
    )
    run = await search_detailed("asyncio", SearchOptions(extra={"reddit_subreddit": "Python"}))
    assert run.engines[0].cost_units == 0.00030
    (hit,) = run.results
    assert hit.url == url and hit.snippet == "Comment: A & B"
    assert hit.published_at == "2026-02-04"
    assert hit.raw_by_engine["reddit"]["thread"] == {"run_id": "run2", "cost_usd": "0.00015"}
    _, listing, _, thread = httpx_mock.get_requests()
    assert json.loads(listing.content)["input"]["q"] == "asyncio (subreddit:Python)"
    assert json.loads(thread.content)["input"] == {"url": url, "limit": 3}
