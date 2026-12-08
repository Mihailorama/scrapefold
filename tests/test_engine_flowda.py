"""FlowdaEngine — vendor mocked with pytest-httpx (SCRAPEFOLD-17)."""

from __future__ import annotations

import json

import pytest
from pytest_httpx import HTTPXMock

from scrapefold.engines.base import EngineError
from scrapefold.engines.flowda import FlowdaEngine, _adapt
from scrapefold.options import ScrapeOptions

_OK = {
    "code": 0,
    "message": "success",
    "data": {
        "credits_used": 1,
        "meta": {"cache_hit": False, "strategy_used": "X1", "result": {"status_code": 200}},
        "outputs": {"markdown": "# React\n\nA library.", "html": "<h1>React</h1><p>A library.</p>"},
    },
}


async def test_success_fills_slots_and_meta(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json=_OK)
    res = await FlowdaEngine(api_key="k").scrape("https://npmjs.test/react")
    assert res.markdown.startswith("# React") and "A library." in res.text and res.html
    assert res.meta["flowda_strategy"] == "X1" and res.meta["status_code"] == 200
    sent = httpx_mock.get_requests()[0]
    assert sent.headers["Authorization"] == "Bearer k"


async def test_vendor_error_raises(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(status_code=402, json={"code": 12001, "message": "no credits"})
    with pytest.raises(EngineError):
        await FlowdaEngine(api_key="k").scrape("https://npmjs.test/react")


def test_adapter_maps_unified_options() -> None:
    body = _adapt(
        ScrapeOptions(country="US", wait_ms=60_000, timeout_s=30, stealth=True),
        "https://x.test/",
    )
    assert body["country"] == "us" and body["timeout_ms"] == 30_000
    assert body["wait_for_ms"] == 15_000 and body["advanced_mode"] is True
    assert json.dumps(body)


def test_missing_key_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLOWDA_API_KEY", raising=False)
    assert FlowdaEngine().is_available() is False
