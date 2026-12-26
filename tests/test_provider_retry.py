"""Offline provider quotas, retry budgets and wrapped target failures."""

import asyncio
import multiprocessing
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pytest_httpx import HTTPXMock

from scrapefold import EngineError, PoliteWaitTooLong, ScrapeOptions, scrape
from scrapefold.crawler import polite
from scrapefold.engines.jina import JinaEngine
from scrapefold.engines.keenable import KeenableEngine

URL = "https://example.com/news"
READERS = ScrapeOptions(engines=("keenable", "jina"))


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(polite, "_domains", {})
    monkeypatch.delenv("SCRAPEFOLD_POLITE_STATE_DIR", raising=False)
    monkeypatch.delenv("KEENABLE_API_URL", raising=False)
    monkeypatch.setenv("JINA_API_KEY", "test")


def test_threaded_provider_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    barrier = threading.Barrier(48)
    lock = threading.Lock()
    calls: list[float] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.keenable.ai"
        with lock:
            now = time.monotonic()
            calls.append(now)
            if sum(now - stamp < 1 for stamp in calls) > 10:
                return httpx.Response(
                    429, headers={"Retry-After": "1"}, json={"message": "limited"}
                )
        return httpx.Response(200, json={"content": "page"})

    def run(i: int) -> str:
        barrier.wait(timeout=15)
        return asyncio.run(scrape(f"{URL}/{i}", READERS)).engine

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw)
    )
    with ThreadPoolExecutor(max_workers=48) as workers:
        assert list(workers.map(run, range(48))) == ["keenable"] * 48
    # Scheduling jitter can still cause a 429 at the transport after admission.
    assert calls[-1] - calls[0] >= 4.5


@pytest.mark.parametrize("status", [429, 503])
async def test_retry_same_engine(status: int, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        status_code=status, headers={"Retry-After": "0"}, json={"message": "limited"}
    )
    httpx_mock.add_response(
        status_code=status, headers={"Retry-After": "0"}, json={"message": "limited"}
    )
    httpx_mock.add_response(json={"content": "success"})
    assert (await scrape(URL, READERS)).engine == "keenable"
    assert len(httpx_mock.get_requests()) == 3


async def test_stated_wait_and_header_precedence(httpx_mock: HTTPXMock) -> None:
    for headers, expected in [({}, 1), ({"Retry-After": "9"}, 9)]:
        httpx_mock.add_response(
            status_code=429, headers=headers, json={"message": "Wait until 12:00 (1s), then retry"}
        )
        with pytest.raises(EngineError) as err:
            await KeenableEngine().scrape(URL)
        assert err.value.status_code == 429
        assert err.value.retry_after_s == expected


@pytest.mark.parametrize(
    "opts",
    [READERS.with_updates(timeout_s=3), READERS.with_updates(polite_max_wait_s=1)],
    ids=["deadline", "max-wait"],
)
async def test_provider_long_wait_falls_through(opts: ScrapeOptions, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        status_code=429, headers={"Retry-After": "10"}, json={"message": "limited"}
    )
    httpx_mock.add_response(text="Success")
    result = await scrape(URL, opts)
    assert [request.url.host for request in httpx_mock.get_requests()] == [
        "api.keenable.ai",
        "r.jina.ai",
    ]
    assert result.engine == "jina"
    assert result.failures == ["keenable:error:HTTP 429: limited"]


async def test_exhaustion_escalates(httpx_mock: HTTPXMock) -> None:
    for _ in range(3):
        httpx_mock.add_response(status_code=503, headers={"Retry-After": "0"})
    httpx_mock.add_response(json={"content": "ok"})
    result = await scrape(URL, ScrapeOptions(engines=("jina", "keenable")))
    assert result.engine == "keenable"
    assert result.failures == ["jina:error:HTTP 503"]


@pytest.mark.parametrize(
    "warning,reason",
    [
        ("Warning: Target URL returned error 403: Forbidden", "HTTP 403"),
        ("Warning: Target URL returned error 503", "HTTP 503"),
        ("Warning: This page maybe requiring CAPTCHA", "CAPTCHA"),
    ],
)
async def test_jina_warning_escalates(warning: str, reason: str, httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        text=f"Title: News\nURL Source: {URL}\n\n{warning}\n\nMarkdown Content:\nNot available"
    )
    httpx_mock.add_response(json={"content": "ok"})
    result = await scrape(URL, ScrapeOptions(engines=("jina", "keenable")))
    assert result.engine == "keenable"
    assert result.failures == [f"jina:suspicious:{reason}"]


async def test_provider_rate_limits(httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(polite, "time", SimpleNamespace(monotonic=lambda: 0.0, time=time.time))
    monkeypatch.delenv("JINA_API_KEY")
    monkeypatch.delenv("JINAAI_API_KEY", raising=False)
    for engine, interval in [
        (JinaEngine(), 3),
        (JinaEngine("test"), 0.12),
        (KeenableEngine(), 0.1),
    ]:
        httpx_mock.add_response(json={"content": "ok"})
        await engine.scrape(URL)
        with pytest.raises(PoliteWaitTooLong) as caught:
            await engine.scrape(URL, ScrapeOptions(polite_max_wait_s=0))
        assert caught.value.wait_s == interval


async def test_generic_http_status(monkeypatch: pytest.MonkeyPatch, httpx_mock: HTTPXMock) -> None:
    async def fetch(self: KeenableEngine, url: str, opts: ScrapeOptions) -> None:
        async with httpx.AsyncClient() as client:
            (await client.get(url)).raise_for_status()

    monkeypatch.setattr(KeenableEngine, "_fetch", fetch)
    httpx_mock.add_response(status_code=503, headers={"Retry-After": "25"})
    httpx_mock.add_response(text="Success")
    result = await scrape(URL, READERS.with_updates(polite_max_wait_s=1))
    assert result.engine == "jina"
    assert result.failures[0].startswith("keenable:error:")
    assert "503" in result.failures[0]


def _provider_slot(directory: Path) -> float:
    asyncio.run(
        polite.pace_provider(
            "jina-keyless", 3, ScrapeOptions(polite_max_wait_s=0, polite_state_dir=directory)
        )
    )
    return time.time()


def test_shared_provider_slot(tmp_path: Path) -> None:
    pytest.importorskip("fcntl")
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as workers:
        started = workers.submit(_provider_slot, tmp_path).result(timeout=30)
        with pytest.raises(PoliteWaitTooLong) as caught:
            _provider_slot(tmp_path)
        assert caught.value.retry_at == pytest.approx(started + 3, abs=0.1)
