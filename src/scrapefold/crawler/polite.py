"""Opt-in robots checks and process-wide pacing for individual HTTP hops."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO
from urllib.robotparser import RobotFileParser

import httpx
import tldextract

from scrapefold._host_utils import same_host, same_hostname
from scrapefold.crawler import sitemap
from scrapefold.crawler.throttle import AutoThrottle, retry_after
from scrapefold.engines.base import (
    PoliteWaitTooLong,
    RedirectScopeViolation,
    RobotsDisallowed,
    RobotsUnavailable,
    ScrapeEngine,
    _deadline,
    _queue_wait,
)
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult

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
            raise RobotsUnavailable("requests", "unsupported robots.txt Request-rate")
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
    pending: int = 0


_domains: dict[str, _Domain] = {}
_guard = threading.Lock()
_throttle = AutoThrottle(min_delay=_MIN_DELAY)


def _check_wait(seconds: float, limit: float | None) -> None:
    if limit is not None and seconds > limit:
        raise PoliteWaitTooLong(seconds, time.time() + seconds)


async def _wait(state: _Domain, limit: float | None) -> None:
    remaining = state.next_at - time.monotonic()
    if remaining > 0:
        _check_wait(remaining, limit)
        await _queue_wait(asyncio.sleep(remaining))


async def _lock(
    path: Path, state: _Domain, limit: float | None, interval: float = _MIN_DELAY
) -> TextIO:
    try:
        import fcntl
    except ImportError:
        raise RobotsUnavailable(
            "requests", "shared polite state requires Unix fcntl.flock"
        ) from None

    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        stream = os.fdopen(fd, "r+", encoding="ascii")
        try:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                # The holder is fetching. Its next request is at least one interval away.
                stream.close()
                _check_wait(interval, limit)
                await _queue_wait(asyncio.sleep(0.05))
                continue
            raw = stream.read()
            if raw:
                data = json.loads(raw)
                remaining = max(data["next_at"], data["retry_at"]) - time.time()
                if remaining > 0:
                    state.next_at = max(state.next_at, time.monotonic() + remaining)
            if state.next_at <= time.monotonic():
                return stream
        except BaseException:
            stream.close()
            raise
        # Release before waiting so other processes can inspect the same deadline.
        stream.close()
        await _wait(state, limit)


@dataclass
class _Slot:
    """One HTTP request, including the robots lookup or a redirect hop."""

    state: _Domain
    domain: str
    opts: ScrapeOptions
    delay: float = _MIN_DELAY
    response: httpx.Response | None = None
    stream: TextIO | None = None

    async def __aenter__(self) -> _Slot:
        directory = self.opts.polite_state_dir or os.getenv("SCRAPEFOLD_POLITE_STATE_DIR")
        if directory:
            name = hashlib.sha256(self.domain.encode()).hexdigest() + ".json"
            self.stream = await _lock(
                Path(directory) / name, self.state, self.opts.polite_max_wait_s
            )
        else:
            await _wait(self.state, self.opts.polite_max_wait_s)
        self.started = time.monotonic()
        return self

    async def __aexit__(self, *exc: object) -> None:
        try:
            now = time.monotonic()
            status = self.response.status_code if self.response is not None else None
            with _guard:
                _throttle.record(
                    self.domain,
                    latency_s=now - self.started,
                    status_code=status,
                    failed=self.response is None,
                )
                delay = max(self.delay, _throttle.delay_for(self.domain))
            retry = 0.0
            if self.response is not None:
                retry = retry_after(
                    self.response.status_code, self.response.headers.get("retry-after", "")
                )
            self.state.next_at = now + max(delay, retry)
            if self.stream is not None:
                wall = time.time()
                self.stream.seek(0)
                json.dump(
                    {"next_at": wall + delay, "retry_at": wall + retry if retry else 0}, self.stream
                )
                self.stream.truncate()
        finally:
            if self.stream is not None:
                self.stream.close()


async def _rules(
    client: httpx.AsyncClient,
    state: _Domain,
    domain: str,
    url: str,
    agent: str,
    opts: ScrapeOptions,
) -> _Rules:
    cached = state.robots.get(url)
    if cached and cached.expires > time.monotonic():
        return cached
    headers = {"User-Agent": agent}
    if cached and cached.etag:
        headers["If-None-Match"] = cached.etag
    current = url
    for _ in range(5):
        async with _Slot(state, domain, opts) as slot:
            response = slot.response = await sitemap._fetch(client, current, headers=headers)
            if response is None:
                raise RobotsUnavailable("requests", "robots.txt unavailable")
            if response.has_redirect_location:
                target = response.url.join(response.headers["location"])
                if not same_hostname(target.host, response.url.host) or not same_host(
                    str(target), url, False
                ):
                    raise RedirectScopeViolation(
                        "requests", f"robots.txt redirect target={target!r}", target=str(target)
                    )
                current = str(target)
                continue
            if response.status_code == 304 and cached:
                rules = cached
                rules.expires = time.monotonic() + _ROBOTS_TTL
            elif response.status_code == 429 or response.status_code >= 500 or response.is_redirect:
                raise RobotsUnavailable(
                    "requests",
                    f"robots.txt HTTP {response.status_code}",
                    robots_status=response.status_code,
                )
            else:
                rules = _parse(response)
                state.robots[url] = rules
            slot.delay = rules.delay(agent)
            return rules
    raise RobotsUnavailable("requests", "too many robots.txt redirects")


async def _turn(
    domain: str, limit: float | None, interval: float
) -> tuple[_Domain, Callable[[], None]]:
    # A thread-safe future per turn keeps FIFO order across independent loops.
    turn: Future[None] = Future()
    with _guard:
        state = _domains.setdefault(domain, _Domain())
        if state.pending:
            estimate = max(0, state.next_at - time.monotonic()) + state.pending * interval
            _check_wait(estimate, limit)
        state.pending += 1
        previous, state.tail = state.tail, turn

    def finish(_: Future[None] | None = None) -> None:
        with _guard:
            state.pending -= 1
        turn.set_result(None)

    if previous is not None:
        try:
            await _queue_wait(asyncio.shield(asyncio.wrap_future(previous)))
        except asyncio.CancelledError:
            # A cancelled waiter must neither release its predecessor nor stall its successor.
            previous.add_done_callback(finish)
            raise
    return state, finish


async def pace_provider(name: str, interval: float, opts: ScrapeOptions) -> None:
    """Space request starts. Release the turn before waiting for the response."""
    bucket = f"provider:{name}"
    state, finish = await _turn(bucket, opts.polite_max_wait_s, interval)
    try:
        directory = opts.polite_state_dir or os.getenv("SCRAPEFOLD_POLITE_STATE_DIR")
        if directory:
            path = Path(directory) / (hashlib.sha256(bucket.encode()).hexdigest() + ".json")
            with await _lock(path, state, opts.polite_max_wait_s, interval) as stream:
                stream.seek(0)
                json.dump({"next_at": time.time() + interval, "retry_at": 0}, stream)
                stream.truncate()
        else:
            await _wait(state, opts.polite_max_wait_s)
        state.next_at = time.monotonic() + interval
    finally:
        finish()


async def polite_get(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], opts: ScrapeOptions
) -> httpx.Response:
    """Serialize a domain across threads without blocking an event loop."""
    page = httpx.URL(url)
    robots_url = str(
        page.copy_with(path="/robots.txt", query=None, fragment=None, username="", password="")
    )
    agent = httpx.Headers(headers)["user-agent"]
    domain = _domain(page.host)
    state, finish = await _turn(domain, opts.polite_max_wait_s, _MIN_DELAY)
    try:
        try:
            rules = await _rules(client, state, domain, robots_url, agent, opts)
        except asyncio.CancelledError as exc:
            # A timed-out robots lookup never authorizes a fallback reader.
            timer = _deadline.get()
            if timer and timer.expired():
                raise RobotsUnavailable("requests", f"timeout after {opts.timeout_s:g}s") from exc
            raise
        except (OSError, ValueError, httpx.HTTPError) as exc:
            raise RobotsUnavailable("requests", str(exc)) from exc
        if url == robots_url:
            return httpx.Response(rules.status, text=rules.text, request=httpx.Request("GET", url))
        if not rules.parser.can_fetch(agent, url):
            raise RobotsDisallowed("requests", f"robots.txt disallows {url}")
        async with _Slot(state, domain, opts, rules.delay(agent)) as slot:
            from scrapefold.engines.requests import _get

            slot.response = await _get(client, url, headers, opts)
            return slot.response
    finally:
        finish()


async def paced_reader(engine: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
    """Take a local fallback turn after Requests has checked this origin's rules."""
    page = httpx.URL(url)
    domain = _domain(page.host)
    state, finish = await _turn(domain, opts.polite_max_wait_s, _MIN_DELAY)
    try:
        robots_url = str(
            page.copy_with(path="/robots.txt", query=None, fragment=None, username="", password="")
        )
        rules = state.robots.get(robots_url)
        delay = rules.delay(opts.user_agent or "scrapefold-requests/0.1") if rules else _MIN_DELAY
        async with _Slot(state, domain, opts, delay) as slot:
            result = await engine.scrape(url, opts)
            slot.response = httpx.Response(result.status_code or 200)
            return result
    finally:
        finish()
