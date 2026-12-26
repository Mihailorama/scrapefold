"""Offline checks for process-wide polite fetches."""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate
from itertools import pairwise
from pathlib import Path

import httpx
import pytest
from pytest_httpx import HTTPXMock

from scrapefold import (
    AllEnginesFailed,
    EngineError,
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
ROBOTS = ROOT + "/robots.txt"
PAGE = ROOT + "/news"
OPTS = ScrapeOptions(polite=True)


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(polite, "_domains", {})
    monkeypatch.setattr(polite, "_throttle", AutoThrottle(min_delay=1))


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    delays = []

    async def record(state: polite._Domain) -> None:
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
        await scrape(PAGE, OPTS)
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


@pytest.mark.parametrize("routed", [False, True])
async def test_off_host_stops_before_new_origin(
    routed: bool, httpx_mock: HTTPXMock, waits: list[float]
) -> None:
    target = "https://www.example.com/news"
    httpx_mock.add_response(url=ROBOTS, status_code=404)
    httpx_mock.add_response(url=PAGE, status_code=301, headers={"Location": target})
    fetch = scrape if routed else get_engine("requests")().scrape
    with pytest.raises(AllEnginesFailed if routed else RedirectScopeViolation) as err:
        await fetch(PAGE, OPTS)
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
    result = await crawl_site(ROOT, OPTS, tmp_path / "out.md")
    assert [page.url for page in result.pages] == [PAGE]
    assert len(httpx_mock.get_requests()) == 4


async def test_cannot_bypass_with_browser() -> None:
    with pytest.raises(ValueError, match="requires the requests engine"):
        await scrape(PAGE, OPTS.with_updates(engines=("lightpanda",)))
    with pytest.raises(EngineError, match="requires the requests engine"):
        await get_engine("lightpanda")().scrape(PAGE, OPTS)
