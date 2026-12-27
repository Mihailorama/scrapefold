"""Run-local limits and streaming outcomes (SCRAPEFOLD-97)."""

import asyncio
from collections import Counter

import pytest

from scrapefold import AllEnginesFailed, EngineError, ScrapeOptions, ScrapeResult, scrape_many
from scrapefold.engines import _REGISTRY
from scrapefold.engines.base import EngineCapabilities, ScrapeEngine

URLS = [f"https://example.com/{i}" for i in range(16)]


def register(monkeypatch, name, fetch):
    cls = type(
        name,
        (ScrapeEngine,),
        {"NAME": name, "_fetch": fetch, "CAPABILITIES": EngineCapabilities(requires_api_key=False)},
    )
    monkeypatch.setitem(_REGISTRY, name, lambda: cls)
    return cls


def page(name, url, status=200):
    return ScrapeResult(url, "page", "page", None, name, 1, meta={"status_code": status})


@pytest.mark.parametrize(
    "name,limits,expected",
    [
        ("requests", None, 4),
        ("impersonate", None, 4),
        ("crawl4ai", None, 3),
        ("firecrawl", None, 2),
        ("scrapingdog", None, 5),
        ("jina", None, 10),
        ("camoufox", {"browsers": 1}, 1),
        ("jina", {"jina": 2}, 2),
    ],
)
async def test_batch_group_limit_and_pool(monkeypatch, name, limits, expected):
    active = peak = 0
    instances = set()
    closed = []

    async def fetch(self, url, opts):
        nonlocal active, peak
        instances.add(self)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        return page(self.NAME, url)

    async def close(self):
        closed.append(self)

    cls = register(monkeypatch, name, fetch)
    monkeypatch.setattr(cls, "aclose", close, raising=False)
    results = [r async for r in scrape_many(URLS, ScrapeOptions(engines=(name,)), 4, limits=limits)]
    assert len(results) == len(URLS)
    assert peak == expected
    assert len(instances) == 1 and set(closed) == instances


async def test_browser_wait_does_not_hold_http_slot(monkeypatch):
    release = asyncio.Event()
    entered = asyncio.Event()

    async def fetch(self, url, opts):
        if self.NAME == "crawl4ai":
            entered.set()
            await release.wait()
            return page(self.NAME, url)
        if url == URLS[0]:
            return page(self.NAME, url, 403)
        await entered.wait()
        return page(self.NAME, url)

    for name in ("requests", "crawl4ai"):
        register(monkeypatch, name, fetch)
    stream = scrape_many(URLS[:2], ScrapeOptions(engines=("requests", "crawl4ai")), 1)
    try:
        assert (await asyncio.wait_for(anext(stream), 2)).url == URLS[1]
        release.set()
        assert (await anext(stream)).url == URLS[0]
    finally:
        await stream.aclose()


async def test_provider_cooldown_skips_waiters_and_resets(monkeypatch):
    calls = Counter()

    async def fetch(self, url, opts):
        calls[self.NAME] += 1
        if self.NAME == "firecrawl":
            await asyncio.sleep(0)
            raise EngineError(self.NAME, "limited", status_code=429, retry_after_s=60)
        return page(self.NAME, url)

    for name in ("firecrawl", "jina"):
        register(monkeypatch, name, fetch)
    for n in (1, 2):
        opts = ScrapeOptions(engines=("firecrawl", "jina"))
        results = [r async for r in scrape_many(URLS, opts, limits={"firecrawl": 1})]
        assert all(r.engine == "jina" for r in results)
        assert calls["firecrawl"] == n
        assert sum(r.attempts[0].kind == "provider_cooldown" for r in results) == len(URLS) - 1


async def test_batch_keeps_failures(monkeypatch):
    async def fetch(self, url, opts):
        return page(self.NAME, url, 403 if url == URLS[0] else 200)

    register(monkeypatch, "requests", fetch)
    results = {r.url: r async for r in scrape_many(URLS[:2], ScrapeOptions(engines=("requests",)))}
    assert isinstance(results[URLS[0]], AllEnginesFailed)
    assert results[URLS[0]].reason == "blocked"
    assert results[URLS[1]].engine == "requests"


@pytest.mark.parametrize("concurrency,window", [(1, 1000), (110, 1100)])
async def test_batch_reads_only_one_window_ahead(monkeypatch, concurrency, window):
    read = 0

    def urls():
        nonlocal read
        for i in range(window + 3):
            read += 1
            yield f"https://example.com/{i}"

    async def fetch(self, url, opts):
        return page(self.NAME, url)

    register(monkeypatch, "requests", fetch)
    stream = scrape_many(urls(), ScrapeOptions(engines=("requests",)), concurrency)
    try:
        assert read == 0
        await anext(stream)
        assert read == window
        await anext(stream)
        assert read == window + 1
        assert len([item async for item in stream]) == window + 1
    finally:
        await stream.aclose()


async def test_batch_outcomes_name_the_requested_url(monkeypatch):
    async def fetch(self, url, opts):
        return page(self.NAME, "https://www.example.com/landed", 403 if url == URLS[0] else 200)

    register(monkeypatch, "requests", fetch)
    results = [r async for r in scrape_many(URLS[:2], ScrapeOptions(engines=("requests",)))]
    asked = {
        r.requested_url if isinstance(r, AllEnginesFailed) else r.meta["requested_url"]
        for r in results
    }
    assert asked == set(URLS[:2])
