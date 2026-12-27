"""Offline deadline and decoded body limits against a loopback HTTP server."""

import asyncio
import gzip
from contextlib import suppress

import httpx
import pytest

from scrapefold import AllEnginesFailed, EngineError, ScrapeOptions, ScrapeResult, scrape
from scrapefold.crawler import polite
from scrapefold.crawler.throttle import AutoThrottle
from scrapefold.engines import _REGISTRY, get_engine
from scrapefold.engines.base import EngineCapabilities, ScrapeEngine


@pytest.fixture
async def origin(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.delenv("SCRAPEFOLD_POLITE_STATE_DIR", raising=False)
    monkeypatch.setattr(polite, "_domains", {})
    monkeypatch.setattr(polite, "_MIN_DELAY", 0.01)
    monkeypatch.setattr(polite, "_throttle", AutoThrottle(min_delay=0.01, start_delay=0.01))

    async def serve(reader, writer):
        try:
            path = (await reader.readuntil(b"\r\n\r\n")).split()[1]
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n")
            if path == b"/gzip":
                writer.write(b"Content-Encoding: gzip\r\n\r\n" + gzip.compress(b"x" * 100))
            elif path == b"/trickle":
                writer.write(b"\r\n")
                while not reader.at_eof():
                    writer.write(b"x")
                    await writer.drain()
                    await asyncio.sleep(0.1)
            elif path == b"/robots.txt":
                writer.write(b"\r\n")
            else:
                writer.write(b"\r\nhello")
        finally:
            writer.close()
            with suppress(ConnectionError):
                await writer.wait_closed()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    async with server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"


@pytest.mark.parametrize(
    "direct, polite_mode", [(True, False), (True, True), (False, False), (False, True)]
)
async def test_trickle_deadline(origin, direct, polite_mode):
    opts = ScrapeOptions(engines=("requests",), timeout_s=1, polite=polite_mode)
    fetch = get_engine("requests")().scrape if direct else scrape
    async with asyncio.timeout(2):
        with pytest.raises(EngineError if direct else AllEnginesFailed, match="timeout after 1s"):
            await fetch(origin + "/trickle", opts)


async def test_decoded_size_limit(origin):
    engine = get_engine("requests")()
    opts = ScrapeOptions(extra={"max_body_bytes": 100})
    assert (await engine.scrape(origin + "/gzip", opts)).text == "x" * 100
    with pytest.raises(EngineError, match="body exceeds 99 bytes"):
        await engine.scrape(origin + "/gzip", opts.with_updates(extra={"max_body_bytes": 99}))


async def test_queue_longer_than_timeout(origin):
    loop = asyncio.get_running_loop()
    started = loop.time()
    polite._domains["127.0.0.1"] = polite._Domain(next_at=started + 1.2)
    result = await scrape(origin, ScrapeOptions(polite=True, timeout_s=1))
    assert result.text == "hello"
    assert loop.time() - started > 1
    assert result.elapsed_ms < 1000


@pytest.mark.parametrize(
    "path,reason", [("/trickle", "timeout after"), ("/gzip", "body exceeds 99 bytes")]
)
@pytest.mark.parametrize("polite_mode", [False, True])
async def test_requests_failure_reaches_reader(origin, monkeypatch, path, reason, polite_mode):
    class Reader(ScrapeEngine):
        NAME = "reader"
        CAPABILITIES = EngineCapabilities(requires_api_key=False)

        async def _fetch(self, url, opts):
            return ScrapeResult(url, "ok", "ok", None, self.NAME, 0)

    monkeypatch.setitem(_REGISTRY, "reader", lambda: Reader)
    opts = ScrapeOptions(
        engines=("requests", "reader"),
        timeout_s=2,
        polite=polite_mode,
        extra={"max_body_bytes": 99},
    )
    async with asyncio.timeout(3):
        result = await scrape(origin + path, opts)
    assert result.engine == "reader"
    assert result.failures[0].startswith(f"requests:error:{reason}")


@pytest.mark.parametrize("provider", ["jina", "keenable"])
async def test_polite_reader_deadline_after_provider_queue(origin, monkeypatch, provider):
    started = asyncio.get_running_loop().time()
    monkeypatch.setenv("JINA_API_KEY", "test")
    monkeypatch.delenv("KEENABLE_API_URL", raising=False)
    polite._domains[f"provider:{provider}"] = polite._Domain(next_at=started + 1.5)
    called = asyncio.Event()

    send = httpx.AsyncClient.send

    async def hang(self, request, **kwargs):
        if request.url.host == "127.0.0.1":
            return await send(self, request, **kwargs)
        called.set()
        await asyncio.sleep(10)

    # Intercept all provider methods, including Keenable POST and Jina GET.
    monkeypatch.setattr(httpx.AsyncClient, "send", hang)
    opts = ScrapeOptions(
        engines=(provider,), polite=True, timeout_s=2, extra={"max_body_bytes": 99}
    )
    async with asyncio.timeout(4):
        with pytest.raises(AllEnginesFailed) as err:
            await scrape(origin + "/gzip", opts)
    assert called.is_set()
    assert err.value.failures == [
        "requests:error:body exceeds 99 bytes",
        f"{provider}:error:timeout after 1s",
    ]


async def test_cap_stops_trickle_before_eof(origin):
    opts = ScrapeOptions(timeout_s=3, extra={"max_body_bytes": 2})
    async with asyncio.timeout(2):
        with pytest.raises(EngineError, match="body exceeds 2 bytes"):
            await get_engine("requests")().scrape(origin + "/trickle", opts)


async def test_robots_timeout_stops_walk(origin, monkeypatch):
    async def slow_rules(*args):
        await asyncio.sleep(10)

    monkeypatch.setattr(polite, "_rules", slow_rules)
    opts = ScrapeOptions(engines=("missing",), polite=True, timeout_s=2)
    with pytest.raises(AllEnginesFailed) as err:
        await scrape(origin, opts)
    assert err.value.failures == ["requests:error:timeout after 1s"]
