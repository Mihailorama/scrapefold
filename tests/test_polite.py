"""Offline checks for process-wide polite fetches."""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import os
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from email.utils import formatdate
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from pytest_httpx import HTTPXMock

from scrapefold import (
    AllEnginesFailed,
    EngineError,
    PoliteWaitTooLong,
    RedirectScopeViolation,
    RobotsDisallowed,
    ScrapeOptions,
    crawl_site,
    scrape,
)
from scrapefold.crawler import polite
from scrapefold.crawler.throttle import AutoThrottle
from scrapefold.engines import get_engine

ROOT = "https://example.com"
WWW = "https://www.example.com"
ROBOTS = ROOT + "/robots.txt"
PAGE = ROOT + "/news"
OPTS = ScrapeOptions(polite=True)


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCRAPEFOLD_POLITE_STATE_DIR", raising=False)
    monkeypatch.setattr(polite, "_domains", {})
    monkeypatch.setattr(polite, "_throttle", AutoThrottle(min_delay=1))


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    delays = []

    async def record(state: polite._Domain, limit: float | None) -> None:
        delays.append(max(0, state.next_at - time.monotonic()))

    monkeypatch.setattr(polite, "_wait", record)
    return delays


async def test_disallow_before_content_and_cached_across_callers(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nDisallow: /news")
    with pytest.raises(RobotsDisallowed):
        await get_engine("requests")().scrape(PAGE, OPTS)
    with pytest.raises(RobotsDisallowed):
        await scrape(PAGE, OPTS)
    assert len(httpx_mock.get_requests()) == 1


async def test_cached_rules_revalidated(httpx_mock: HTTPXMock, waits: list[float]) -> None:
    httpx_mock.add_response(
        url=ROBOTS, headers={"ETag": '"v1"'}, text="User-agent: *\nDisallow: /news"
    )
    for _ in range(2):
        with pytest.raises(RobotsDisallowed):
            await scrape(PAGE, OPTS)
    assert len(httpx_mock.get_requests()) == 1
    polite._domains["example.com"].robots[ROBOTS].expires = 0
    httpx_mock.add_response(url=ROBOTS, status_code=304, match_headers={"If-None-Match": '"v1"'})
    with pytest.raises(RobotsDisallowed):
        await scrape(PAGE, OPTS)
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.parametrize("rate,seconds", [("2/30", 15), ("3/1m", 20)])
async def test_request_rate(
    rate: str, seconds: int, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    httpx_mock.add_response(url=ROBOTS, text=f"User-agent: *\nRequest-rate: {rate}")
    httpx_mock.add_response(url=PAGE, text="ok")
    await scrape(PAGE, OPTS)
    assert waits[-1] == pytest.approx(seconds, abs=0.1)


async def test_unknown_rate_window_holds_page(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nRequest-rate: 3/1m 0400-2200")
    with pytest.raises(EngineError, match="Request-rate"):
        await get_engine("requests")().scrape(PAGE, OPTS)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 200])
async def test_missing_or_html_robots(
    status: int, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    body = "User-agent: *\nDisallow: /"
    httpx_mock.add_response(
        url=ROBOTS, status_code=status, text=("<HTML>\n" if status == 200 else "") + body
    )
    httpx_mock.add_response(url=PAGE, text="ok")
    assert (await scrape(PAGE, OPTS)).text == "ok"


@pytest.mark.parametrize("status", [429, 503])
async def test_robots_failure_backs_off_without_page(
    status: int, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    httpx_mock.add_response(url=ROBOTS, status_code=status, headers={"Retry-After": "75"})
    with pytest.raises(AllEnginesFailed, match=str(status)):
        await scrape(PAGE, OPTS)
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nDisallow: /")
    with pytest.raises(RobotsDisallowed):
        await scrape(PAGE, OPTS)
    assert waits[-1] == pytest.approx(75, abs=0.1)


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize("date", [True, False])
async def test_retry_after_across_subdomains(
    status: int, date: bool, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    retry = formatdate(time.time() + 90, usegmt=True) if date else "90"
    httpx_mock.add_response(url=ROBOTS, status_code=404)
    httpx_mock.add_response(url=PAGE, status_code=status, headers={"Retry-After": retry})
    with pytest.raises(AllEnginesFailed):
        await scrape(PAGE, OPTS.with_updates(engines=("requests",)))
    httpx_mock.add_response(
        url="https://blog.example.com/robots.txt", text="User-agent: *\nDisallow: /"
    )
    with pytest.raises(RobotsDisallowed):
        await scrape("https://blog.example.com/news", OPTS)
    assert waits[-1] == pytest.approx(90, abs=1.5)


async def test_per_agent_delay_and_redirect_disallow(
    httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    httpx_mock.add_response(
        url=ROBOTS, text="User-agent: Reader\nCrawl-delay: 5\nDisallow: /private"
    )
    httpx_mock.add_response(url=PAGE, status_code=302, headers={"Location": "/private"})
    with pytest.raises(RobotsDisallowed):
        await scrape(PAGE, OPTS.with_updates(user_agent="Reader/1.0", cookies={"session": "value"}))
    assert waits[-1] == pytest.approx(5, abs=0.1)
    first, second = httpx_mock.get_requests()
    assert first.headers["user-agent"] == second.headers["user-agent"] == "Reader/1.0"
    assert "cookie" not in first.headers


@pytest.mark.parametrize("source,destination", [(ROOT, WWW), (WWW, ROOT)])
async def test_www_page_redirect_checks_destination_robots(
    source: str, destination: str, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    target = destination + "/news"
    httpx_mock.add_response(url=source + "/robots.txt", status_code=404)
    httpx_mock.add_response(url=source + "/news", status_code=301, headers={"Location": target})
    httpx_mock.add_response(url=destination + "/robots.txt", status_code=404)
    httpx_mock.add_response(url=target, text="ok")
    assert (await scrape(source + "/news", OPTS)).url == target
    assert [str(req.url) for req in httpx_mock.get_requests()] == [
        source + "/robots.txt",
        source + "/news",
        destination + "/robots.txt",
        target,
    ]


async def test_www_page_redirect_respects_new_disallow(
    httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    httpx_mock.add_response(url=ROBOTS, status_code=404)
    httpx_mock.add_response(url=PAGE, status_code=302, headers={"Location": WWW + "/news"})
    httpx_mock.add_response(url=WWW + "/robots.txt", text="User-agent: *\nDisallow: /news")
    with pytest.raises(RobotsDisallowed):
        await scrape(PAGE, OPTS)


async def test_www_robots_redirect(httpx_mock: HTTPXMock, waits: list[float]) -> None:
    httpx_mock.add_response(url=ROBOTS, status_code=301, headers={"Location": WWW + "/robots.txt"})
    httpx_mock.add_response(url=WWW + "/robots.txt", text="User-agent: *\nDisallow: /news")
    with pytest.raises(RobotsDisallowed):
        await scrape(PAGE, OPTS)


@pytest.mark.parametrize("routed", [False, True])
async def test_off_host_stops_before_new_origin(
    routed: bool, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    target = "https://store.example.com/news"
    httpx_mock.add_response(url=WWW + "/robots.txt", status_code=404)
    httpx_mock.add_response(url=WWW + "/news", status_code=301, headers={"Location": target})
    scope = {"root": WWW, "follow_subdomains": True}
    fetch = scrape if routed else get_engine("requests")().scrape
    with pytest.raises(AllEnginesFailed if routed else RedirectScopeViolation) as err:
        await fetch(WWW + "/news", OPTS.with_updates(extra={"same_host_redirect_scope": scope}))
    assert err.value.target == target
    assert len(httpx_mock.get_requests()) == 2


async def test_crawl_checks_discovery_and_pages_without_head(
    tmp_path: Path, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nDisallow: /news")
    httpx_mock.add_response(
        url=ROOT + "/sitemap.xml",
        headers={"Content-Type": "application/xml"},
        text=f"<urlset><url><loc>{PAGE}</loc></url></urlset>",
    )
    result = await crawl_site(ROOT, OPTS, tmp_path / "site.md")
    assert not result.pages and "RobotsDisallowed" in result.failures[0]
    assert len(httpx_mock.get_requests()) == 2


def test_domain_keys() -> None:
    assert polite._domain("a.example.co.uk") == polite._domain("example.co.uk") == "example.co.uk"
    assert polite._domain("other.co.uk") == "other.co.uk"


def test_threaded_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    barrier = threading.Barrier(4)
    seen: list[tuple[str, float]] = []

    async def send(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: object
    ) -> httpx.Response:
        seen.append((request.url.path, time.monotonic()))
        return httpx.Response(200, text="ok", request=request)

    def run(i: int) -> str:
        barrier.wait(timeout=10)
        fetch = scrape if i % 2 else get_engine("requests")().scrape
        return asyncio.run(fetch(PAGE, OPTS)).text

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with ThreadPoolExecutor(max_workers=4) as executor:
        assert list(executor.map(run, range(4))) == ["ok"] * 4
    assert [path for path, _ in seen] == ["/robots.txt"] + ["/news"] * 4
    assert all(b[1] - a[1] >= 0.99 for a, b in pairwise(seen))


async def test_default_does_not_fetch_robots(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=PAGE, text="ok")
    assert (await scrape(PAGE, ScrapeOptions(engines=("requests",)))).text == "ok"


async def test_cancelled_waiter_preserves_queue(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    calls = []

    async def send(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: object
    ) -> httpx.Response:
        calls.append(request.url.path)
        started.set()
        await release.wait()
        return httpx.Response(200, text="ok", request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    first = asyncio.create_task(scrape(PAGE, OPTS))
    await asyncio.wait_for(started.wait(), 5)
    middle = asyncio.create_task(scrape(PAGE + "/2", OPTS))
    last = asyncio.create_task(scrape(PAGE + "/3", OPTS))
    await asyncio.sleep(0)
    middle.cancel()
    with pytest.raises(asyncio.CancelledError):
        await middle
    assert calls == ["/robots.txt"]
    release.set()
    await asyncio.wait_for(asyncio.gather(first, last), 5)
    assert calls == ["/robots.txt", "/news", "/news/3"]


async def test_robots_redirect_stops_at_host_boundary(
    httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    httpx_mock.add_response(url=ROBOTS, status_code=302, headers={"Location": "/rules"})
    target = "https://example.net/robots.txt"
    httpx_mock.add_response(url=ROOT + "/rules", status_code=302, headers={"Location": target})
    with pytest.raises(AllEnginesFailed) as err:
        await scrape(PAGE, OPTS)
    assert err.value.target == target


async def test_upgrade_checks_new_origin(httpx_mock: HTTPXMock, waits: list[float]) -> None:
    httpx_mock.add_response(url="http://example.com/robots.txt", status_code=404)
    httpx_mock.add_response(
        url="http://example.com/news", status_code=301, headers={"Location": PAGE}
    )
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nDisallow: /")
    with pytest.raises(RobotsDisallowed):
        await scrape("http://example.com/news", OPTS)


async def test_crawl_reuses_robots_for_sitemap(
    tmp_path: Path, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    httpx_mock.add_response(url=ROBOTS, text=f"User-agent: *\nSitemap: {ROOT}/index.xml")
    httpx_mock.add_response(url=ROOT + "/sitemap.xml", status_code=404)
    httpx_mock.add_response(
        url=ROOT + "/index.xml", text=f"<urlset><url><loc>{PAGE}</loc></url></urlset>"
    )
    httpx_mock.add_response(url=PAGE, text="ok")
    result = await crawl_site(ROOT, OPTS.with_updates(engines=("requests",)), tmp_path / "out.md")
    assert [page.url for page in result.pages] == [PAGE]
    assert len(httpx_mock.get_requests()) == 4


async def test_cannot_bypass_with_browser() -> None:
    with pytest.raises(EngineError, match="requires the requests engine"):
        await get_engine("lightpanda")().scrape(PAGE, OPTS)


def _worker(url: str, mode: str) -> tuple[int, list[float]]:
    """A fresh interpreter with no inherited FIFO, robots cache or clock mocks."""
    calls = []

    async def send(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: object
    ) -> httpx.Response:
        assert mode != "check", "a persisted cooldown must prevent even the robots request"
        calls.append(time.time())
        if request.url.path == "/robots.txt":
            return httpx.Response(404, request=request)
        if mode == "rate":
            return httpx.Response(429, headers={"Retry-After": "120"}, request=request)
        return httpx.Response(200, text="ok", request=request)

    opts = OPTS.with_updates(polite_max_wait_s=0 if mode == "check" else None)
    with patch.object(httpx.AsyncClient, "send", send):
        asyncio.run(get_engine("requests")().scrape(url, opts))
    return os.getpid(), calls


@pytest.mark.skipif(sys.platform == "win32", reason="requires flock")
def test_shared_domain_paces_processes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPEFOLD_POLITE_STATE_DIR", str(tmp_path))
    with ProcessPoolExecutor(2, mp_context=multiprocessing.get_context("spawn")) as workers:
        a = workers.submit(_worker, PAGE, "ok")
        b = workers.submit(_worker, "https://blog.example.com/news", "ok")
        first, second = a.result(timeout=30), b.result(timeout=30)
    assert first[0] != second[0]
    calls = sorted(first[1] + second[1])
    assert len(calls) == 4
    assert all(b - a >= 0.99 for a, b in pairwise(calls))
    (path,) = tmp_path.iterdir()
    data = json.loads(path.read_text())
    assert data["next_at"] >= calls[-1] + 0.99
    assert data["retry_at"] == 0


@pytest.mark.skipif(sys.platform == "win32", reason="requires flock")
def test_retry_after_survives_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRAPEFOLD_POLITE_STATE_DIR", str(tmp_path))
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(1, mp_context=context) as writer:
        _, calls = writer.submit(_worker, PAGE, "rate").result(timeout=30)
    (path,) = tmp_path.iterdir()
    data = json.loads(path.read_text())
    assert data["retry_at"] == pytest.approx(calls[-1] + 120, abs=1)
    with (
        ProcessPoolExecutor(1, mp_context=context) as reader,
        pytest.raises(PoliteWaitTooLong) as caught,
    ):
        reader.submit(_worker, PAGE, "check").result(timeout=30)
    assert 0 < caught.value.wait_s <= 120
    assert caught.value.retry_at == pytest.approx(data["retry_at"], abs=0.01)


@pytest.mark.parametrize("shared", [False, True])
async def test_max_wait_does_not_stall_next_turn(
    shared: bool, tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    if shared and sys.platform == "win32":
        pytest.skip("requires flock")
    opts = OPTS.with_updates(polite_state_dir=tmp_path if shared else None)
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nCrawl-delay: 2")
    httpx_mock.add_response(url=PAGE, text="ok")
    with pytest.raises(PoliteWaitTooLong) as caught:
        await asyncio.wait_for(scrape(PAGE, opts.with_updates(polite_max_wait_s=0.1)), 1.5)
    error = caught.value
    assert isinstance(error, EngineError)
    assert error.wait_s == pytest.approx(2, abs=0.1)
    assert error.retry_at == pytest.approx(time.time() + 2, abs=0.1)
    assert len(httpx_mock.get_requests()) == 1
    assert (await asyncio.wait_for(scrape(PAGE, opts), 5)).text == "ok"


async def test_queue_estimate_rejects_before_joining(
    monkeypatch: pytest.MonkeyPatch, waits: list[float]
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    async def send(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: object
    ) -> httpx.Response:
        started.set()
        await release.wait()
        return httpx.Response(200, text="ok", request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    first = asyncio.create_task(scrape(PAGE, OPTS))
    await asyncio.wait_for(started.wait(), 5)
    try:
        with pytest.raises(PoliteWaitTooLong) as caught:
            await asyncio.wait_for(scrape(PAGE, OPTS.with_updates(polite_max_wait_s=0)), 1)
        assert caught.value.wait_s >= 1
    finally:
        release.set()
        await first
    assert (await asyncio.wait_for(scrape(PAGE, OPTS), 5)).text == "ok"


async def test_fcntl_required_only_for_shared_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    monkeypatch.setitem(sys.modules, "fcntl", None)
    with pytest.raises(AllEnginesFailed, match="Unix fcntl"):
        await scrape(PAGE, OPTS.with_updates(polite_state_dir=tmp_path))
    httpx_mock.add_response(url=ROBOTS, status_code=404)
    httpx_mock.add_response(url=PAGE, text="ok")
    assert (await scrape(PAGE, OPTS)).text == "ok"


async def test_named_readers_after_polite_requests(
    httpx_mock: HTTPXMock, waits: list[float], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from scrapefold import ScrapeAttempt
    from scrapefold.cache import Cache
    from scrapefold.engines.lightpanda import LightpandaEngine

    async def fail(self: LightpandaEngine, url: str, opts: ScrapeOptions) -> None:
        assert not opts.polite
        raise EngineError("lightpanda", "timed out")

    monkeypatch.setattr(LightpandaEngine, "is_available", lambda self: True)
    monkeypatch.setattr(LightpandaEngine, "_fetch", fail)
    monkeypatch.delenv("KEENABLE_API_URL", raising=False)
    httpx_mock.add_response(url=ROBOTS, status_code=404)
    httpx_mock.add_response(url=PAGE, status_code=403, text="Access denied")
    httpx_mock.add_response(json={"content": "article"})
    result = await scrape(
        PAGE, OPTS.with_updates(engines=("lightpanda", "requests", "keenable", "jina"))
    )
    assert result.engine == "keenable"
    assert result.failures == ["requests:suspicious", "lightpanda:error:timed out"]
    assert result.attempts == [
        ScrapeAttempt("requests", "suspicious", 403),
        ScrapeAttempt("lightpanda", "error", message="timed out"),
        ScrapeAttempt("keenable", "success", 200),
    ]
    cache = Cache(tmp_path)
    await cache.set("article", result)
    cached = await cache.get("article")
    assert cached and cached.attempts == result.attempts


async def test_readers_never_bypass_disallow(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nDisallow: /news")
    with pytest.raises(RobotsDisallowed):
        await scrape(PAGE, OPTS.with_updates(engines=("jina",)))
    assert len(httpx_mock.get_requests()) == 1


async def test_readers_never_bypass_failed_robots(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=ROBOTS, status_code=503)
    with pytest.raises(AllEnginesFailed) as err:
        await scrape(PAGE, OPTS.with_updates(engines=("jina",)))
    assert err.value.failures == ["requests:error:robots.txt HTTP 503"]
    assert err.value.attempts[0].engine == "requests"
    assert err.value.attempts[0].status_code == 503
    assert len(httpx_mock.get_requests()) == 1


async def test_polite_default_paces_local_fallback(
    httpx_mock: HTTPXMock, waits: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    from scrapefold import ScrapeResult

    async def read(self, url, opts):
        assert not opts.polite
        assert waits[-1] == pytest.approx(5, abs=0.1)
        return ScrapeResult(url, "ok", "ok", None, self.NAME, 1)

    cls = get_engine("impersonate")
    monkeypatch.setattr(cls, "is_available", lambda self: True)
    monkeypatch.setattr(cls, "_fetch", read)
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nCrawl-delay: 5")
    httpx_mock.add_response(url=PAGE, status_code=403, text="Forbidden")
    result = await scrape(PAGE, OPTS)
    assert result.engine == "impersonate"
    assert result.failures == ["requests:suspicious"]
    assert len(waits) == 3


async def test_default_ladder_ignores_robots(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=ROBOTS, text="User-agent: *\nDisallow: /", is_optional=True)
    httpx_mock.add_response(url=PAGE, text="ok")
    assert (await scrape(PAGE)).text == "ok"
    assert [str(req.url) for req in httpx_mock.get_requests()] == [PAGE]


async def test_reader_omitting_requests_still_starts_with_requests(
    httpx_mock: HTTPXMock, waits: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JINA_API_KEY", "configured")
    httpx_mock.add_response(url=ROBOTS, status_code=404)
    httpx_mock.add_response(url=PAGE, status_code=403, text="Forbidden")
    httpx_mock.add_response(url="https://r.jina.ai/" + PAGE, text="Article")
    opts = OPTS.with_updates(engines=("jina",), extra={"jina_keyless": True})
    result = await scrape(PAGE, opts)
    assert [a.engine for a in result.attempts] == ["requests", "jina"]
    sent = httpx_mock.get_requests()[-1]
    assert "authorization" not in sent.headers
    assert "x-keyless" not in sent.headers
