"""Opt-in robots checks and process-wide pacing for individual HTTP hops."""

from __future__ import annotations

import asyncio
import re
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from urllib.robotparser import RobotFileParser

import httpx
import tldextract

from scrapefold._host_utils import same_host
from scrapefold.crawler import sitemap
from scrapefold.crawler.throttle import AutoThrottle, retry_after
from scrapefold.engines.base import EngineError, RedirectScopeViolation, RobotsDisallowed

_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)
_ROBOTS_TTL = 86400
_MIN_DELAY = 1.0


def _domain(host: str) -> str:
    host = host.rstrip(".")
    return _extract(host).top_domain_under_public_suffix or host


@dataclass
class _Rules:
    parser: RobotFileParser
    interval: float
    text: str
    status: int
    etag: str
    expires: float

    def delay(self, agent: str) -> float:
        return max(self.interval, float(self.parser.crawl_delay(agent) or 0))


def _parse(response: httpx.Response) -> _Rules:
    text = response.content.decode("utf-8-sig", "replace")
    if (
        response.status_code >= 400
        or "html" in response.headers.get("content-type", "").lower()
        or re.search(r"<!doctype\s+html|<html\b", text[:2000], re.I)
    ):
        text = ""
    parser = RobotFileParser()
    parser.parse(text.splitlines())
    # robotparser silently ignores unsupported windows and unit suffixes.
    interval = _MIN_DELAY
    for value in re.findall(r"^\s*request-rate\s*:\s*([^#\r\n]*)", text, re.I | re.M):
        rate = re.fullmatch(r"([1-9]\d*)\s*/\s*([1-9]\d*)([smhd]?)", value.strip().lower())
        if not rate:
            raise EngineError("requests", "unsupported robots.txt Request-rate")
        unit = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[rate[3]]
        interval = max(interval, int(rate[2]) * unit / int(rate[1]))
    return _Rules(
        parser,
        interval,
        text,
        response.status_code,
        response.headers.get("etag", ""),
        time.monotonic() + _ROBOTS_TTL,
    )


@dataclass
class _Domain:
    tail: Future[None] | None = None
    robots: dict[str, _Rules] = field(default_factory=dict)
    next_at: float = 0


_domains: dict[str, _Domain] = {}
_guard = threading.Lock()
_throttle = AutoThrottle(min_delay=_MIN_DELAY)


async def _wait(state: _Domain) -> None:
    remaining = state.next_at - time.monotonic()
    if remaining > 0:
        await asyncio.sleep(remaining)


def _record(
    state: _Domain, domain: str, started: float, response: httpx.Response | None, delay: float
) -> None:
    now = time.monotonic()
    status = response.status_code if response is not None else None
    with _guard:
        _throttle.record(
            domain, latency_s=now - started, status_code=status, failed=response is None
        )
        delay = max(delay, _throttle.delay_for(domain))
    if response is not None:
        delay = max(
            delay, retry_after(response.status_code, response.headers.get("retry-after", ""))
        )
    state.next_at = now + delay


async def _rules(
    client: httpx.AsyncClient, state: _Domain, domain: str, url: str, agent: str
) -> _Rules:
    cached = state.robots.get(url)
    if cached and cached.expires > time.monotonic():
        return cached
    headers = {"User-Agent": agent}
    if cached and cached.etag:
        headers["If-None-Match"] = cached.etag
    current = url
    for _ in range(5):
        await _wait(state)
        started = time.monotonic()
        response = await sitemap._fetch(client, current, headers=headers)
        _record(state, domain, started, response, _MIN_DELAY)
        if response is None:
            raise EngineError("requests", "robots.txt unavailable")
        if not response.has_redirect_location:
            break
        target = response.url.join(response.headers["location"])
        if target.host != response.url.host or not same_host(str(target), url, False):
            raise RedirectScopeViolation(
                "requests", f"robots.txt redirect target={target!r}", target=str(target)
            )
        current = str(target)
    else:
        raise EngineError("requests", "too many robots.txt redirects")
    if response.status_code == 304 and cached:
        rules = cached
        rules.expires = time.monotonic() + _ROBOTS_TTL
    elif response.status_code == 429 or response.status_code >= 500 or response.is_redirect:
        raise EngineError("requests", f"robots.txt HTTP {response.status_code}")
    else:
        rules = _parse(response)
        state.robots[url] = rules
    state.next_at = max(state.next_at, time.monotonic() + rules.delay(agent))
    return rules


async def polite_get(
    client: httpx.AsyncClient, url: str, headers: dict[str, str]
) -> httpx.Response:
    """Serialize a domain across threads without blocking an event loop."""
    page = httpx.URL(url)
    robots_url = str(
        page.copy_with(path="/robots.txt", query=None, fragment=None, username="", password="")
    )
    agent = httpx.Headers(headers)["user-agent"]
    domain = _domain(page.host)
    # A thread-safe future per turn keeps FIFO order across independent loops.
    turn: Future[None] = Future()
    with _guard:
        state = _domains.setdefault(domain, _Domain())
        previous, state.tail = state.tail, turn
    if previous is not None:
        try:
            await asyncio.shield(asyncio.wrap_future(previous))
        except asyncio.CancelledError:
            # A cancelled waiter must neither release its predecessor nor stall its successor.
            previous.add_done_callback(lambda _: turn.set_result(None))
            raise
    try:
        rules = await _rules(client, state, domain, robots_url, agent)
        if url == robots_url:
            return httpx.Response(rules.status, text=rules.text, request=httpx.Request("GET", url))
        if not rules.parser.can_fetch(agent, url):
            raise RobotsDisallowed("requests", f"robots.txt disallows {url}")
        delay = rules.delay(agent)
        await _wait(state)
        started = time.monotonic()
        response = None
        try:
            response = await client.get(url, headers=headers)
            return response
        finally:
            _record(state, domain, started, response, delay)
    finally:
        turn.set_result(None)
