"""Tests for EnginePool — engine instance caching across multiple walks."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from scrapefold import RedirectScopeViolation, ScrapeOptions, crawl_site, scrape_many
from scrapefold.engines import _REGISTRY
from scrapefold.engines.base import EngineCapabilities, ScrapeEngine
from scrapefold.pool import EnginePool


def _make_stub_engine(name: str, *, ctor_log: list[str]) -> type[ScrapeEngine]:
    class _Stub(ScrapeEngine):
        NAME = name
        CAPABILITIES = EngineCapabilities()
        SUPPORTED_OPTIONS = frozenset()

        def __init__(self) -> None:
            super().__init__()
            ctor_log.append(name)

        async def _fetch(self, url: str, opts: Any) -> Any:
            from scrapefold.result import ScrapeResult

            return ScrapeResult(
                url=url,
                text="x",
                markdown="# x",
                html=None,
                engine=self.NAME,
                elapsed_ms=1,
            )

    return _Stub


async def test_pool_caches_engine_across_get_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctor_log: list[str] = []
    cls = _make_stub_engine("pooltest", ctor_log=ctor_log)
    monkeypatch.setitem(_REGISTRY, "pooltest", lambda: cls)

    pool = EnginePool()
    e1 = pool.get("pooltest")
    e2 = pool.get("pooltest")

    assert e1 is e2
    assert ctor_log == ["pooltest"]  # constructor called exactly once


async def test_pool_aclose_closes_all_engines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed: list[str] = []

    class _Stub(ScrapeEngine):
        NAME = "p_close"
        CAPABILITIES = EngineCapabilities()
        SUPPORTED_OPTIONS = frozenset()

        async def _fetch(self, url: str, opts: Any) -> Any:
            from scrapefold.result import ScrapeResult

            return ScrapeResult(
                url=url,
                text="x",
                markdown="# x",
                html=None,
                engine=self.NAME,
                elapsed_ms=1,
            )

        async def aclose(self) -> None:
            closed.append(self.NAME)

    monkeypatch.setitem(_REGISTRY, "p_close", lambda: _Stub)

    pool = EnginePool()
    pool.get("p_close")
    await pool.aclose()

    assert closed == ["p_close"]
    # Idempotent close
    await pool.aclose()
    assert closed == ["p_close"]


async def test_pool_get_unknown_engine_raises_keyerror() -> None:
    pool = EnginePool()
    with pytest.raises(KeyError):
        pool.get("does-not-exist")


async def test_pool_aclose_propagates_to_engine_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When the pool closes, each engine's aclose() must release its
    httpx.AsyncClient / SDK client reference."""
    from scrapefold.engines import _REGISTRY
    from scrapefold.engines.base import EngineCapabilities, ScrapeEngine
    from scrapefold.pool import EnginePool

    state: dict[str, Any] = {"client": object(), "closed": False}

    class _ClientEngine(ScrapeEngine):
        NAME = "client_engine"
        CAPABILITIES = EngineCapabilities()
        SUPPORTED_OPTIONS = frozenset()

        def __init__(self) -> None:
            super().__init__()
            self._client = state["client"]

        async def _fetch(self, url: str, opts: Any) -> Any:
            from scrapefold.result import ScrapeResult

            return ScrapeResult(
                url=url,
                text="x",
                markdown="# x",
                html=None,
                engine=self.NAME,
                elapsed_ms=1,
            )

        async def aclose(self) -> None:
            self._client = None
            state["closed"] = True

    monkeypatch.setitem(_REGISTRY, "client_engine", lambda: _ClientEngine)

    pool = EnginePool()
    engine = pool.get("client_engine")
    assert engine._client is state["client"]  # type: ignore[attr-defined]
    await pool.aclose()
    assert state["closed"] is True
    assert engine._client is None  # type: ignore[attr-defined]


@pytest.fixture
def http_clients(monkeypatch, installed_sdk):
    """Use HTTPX's offline transport for both engines, including curl's GET spelling."""
    clients = []

    class Client(httpx.AsyncClient):
        def __init__(self, **kwargs):
            kwargs.pop("impersonate", None)
            super().__init__(**kwargs)
            if "cookies" in kwargs:  # exclude the crawler's HEAD client
                clients.append(self)

        async def get(self, url, *, allow_redirects, headers):
            return await super().get(url, headers=headers, follow_redirects=allow_redirects)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setattr("scrapefold.engines.impersonate._session_class", lambda: Client)
    return clients


@pytest.mark.parametrize("engine", ["requests", "impersonate"])
async def test_http_clients_scoped_to_run_and_origin(
    engine, http_clients, httpx_mock, monkeypatch, tmp_path
):
    urls = ["https://a.test/one", "https://a.test/two", "https://b.test/three"]
    opts = ScrapeOptions(engines=(engine,))
    for url in urls + urls[:2]:
        httpx_mock.add_response(method="GET", url=url, text="page", headers={"Set-Cookie": "a=1"})
    results = [r async for r in scrape_many(urls, opts, concurrency=1)]
    assert [r.text for r in results] == ["page"] * 3
    assert len(http_clients) == 2 and all(c.is_closed for c in http_clients)

    monkeypatch.setattr(
        "scrapefold.crawler.sitemap.discover_urls", AsyncMock(return_value=urls[:2])
    )
    for url in urls[:2]:
        httpx_mock.add_response(method="HEAD", url=url)
    crawl = await crawl_site(urls[0], opts, tmp_path / "out.md", concurrency=1)
    assert len(crawl.pages) == 2
    assert len(http_clients) == 3 and all(c.is_closed for c in http_clients)
    assert all("cookie" not in request.headers for request in httpx_mock.get_requests())


@pytest.mark.parametrize("engine", ["requests", "impersonate"])
async def test_cancel_batch_closes_idle_and_busy_clients(engine, http_clients, httpx_mock):
    started = asyncio.Event()

    async def block(request):
        started.set()
        await asyncio.Future()

    urls = ["https://a.test/", "https://b.test/"]
    httpx_mock.add_response(url=urls[0], text="page")
    httpx_mock.add_callback(block, url=urls[1])
    stream = scrape_many(urls, ScrapeOptions(engines=(engine,)), concurrency=1)
    try:
        assert (await anext(stream)).text == "page"
        await asyncio.wait_for(started.wait(), 5)
    finally:
        await stream.aclose()
    assert len(http_clients) == 2 and all(c.is_closed for c in http_clients)


@pytest.mark.parametrize("engine", ["requests", "impersonate"])
async def test_http_reuse_preserves_request_options_and_redirect_scope(
    engine, http_clients, httpx_mock
):
    url = "https://a.test/"
    pool = EnginePool(_reuse_http=True)
    reader = pool.get(engine)
    opts = ScrapeOptions(extra={"same_host_redirect_scope": {"root": url}})
    for _ in range(3):
        httpx_mock.add_response(url=url, text="page")
    httpx_mock.add_response(url=url, status_code=302, headers={"location": "https://b.test/"})
    try:
        await reader.scrape(url, opts.with_updates(custom_headers={"X-Page": "one"}))
        await reader.scrape(url, opts.with_updates(proxy="http://proxy.test:8080"))
        await reader.scrape(url, opts.with_updates(cookies={"page": "three"}))
        with pytest.raises(RedirectScopeViolation):
            await reader.scrape(url, opts)
    finally:
        await pool.aclose()
    assert len(http_clients) == 3 and all(c.is_closed for c in http_clients)
    headers = [r.headers for r in httpx_mock.get_requests()]
    assert [h.get("x-page") for h in headers] == ["one", None, None, None]
    assert [h.get("cookie") for h in headers] == [None, None, "page=three", None]
