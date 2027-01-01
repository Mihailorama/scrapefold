"""Scrapling stealth engine for scrapefold.

Uses ``AsyncStealthySession`` (Playwright + stealth patches) for JS-rendered pages
with bot-detection evasion. Free / local — no API key required.

SDK: scrapling (install with ``pip install scrapefold[scrapling]`` or
     ``pip install 'scrapling[fetchers]>=0.4'``).

The SDK is lazy-imported inside ``_fetch`` so that importing scrapefold does
NOT require scrapling to be installed.

Introspected signature (scrapling 0.4.x):
  AsyncStealthySession(**kwargs: Unpack[StealthSession]).fetch(url: str) -> Response
  StealthSession key fields: useragent, extra_headers, cookies, timeout,
      wait, wait_selector, proxy
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Coroutine
from contextlib import suppress
from typing import Any

from scrapefold.engines.base import EngineCapabilities, ScrapeEngine
from scrapefold.envfile import headed
from scrapefold.html_to_text import html_to_both
from scrapefold.options import (
    ScrapeOptions,
    build_target_headers,
    cookies_to_playwright_list,
    strip_extra_prefix,
)
from scrapefold.result import ScrapeResult

_DEFAULT_OPTS = ScrapeOptions()
_IDLE_MS = 10_000
_READ_S = 5  # kept back from timeout_s: closing the browser counts too and takes up to 2 s

logger = logging.getLogger(__name__)


def _load_stealth_session() -> Any:
    try:
        from scrapling.fetchers import AsyncStealthySession
    except ImportError as exc:
        raise ImportError(
            "scrapling is required for ScraplingStealthEngine. "
            "Install it with: pip install 'scrapling[fetchers]>=0.4'"
        ) from exc
    return AsyncStealthySession


async def _finish(operation: Coroutine[Any, Any, None]) -> None:
    """Defer cancellation until the driver has finished starting or stopping."""
    task = asyncio.create_task(operation)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        drained = asyncio.gather(task, return_exceptions=True)
        while not drained.done():
            with suppress(asyncio.CancelledError):
                await asyncio.shield(drained)
        raise


def _settle(timeout_s: float, wait_ms: float = 0, then: Any = None) -> Any:
    """Build a page_action that waits for network idle and keeps the page if it never comes.

    The wait ends after ``_IDLE_MS``, or earlier so the page can be read and
    the browser closed before ``timeout_s`` runs out. ``then`` is the caller's own page_action.
    """
    deadline = time.monotonic() + timeout_s - wait_ms / 1000 - _READ_S

    async def action(page: Any) -> None:
        budget = min(_IDLE_MS, int((deadline - time.monotonic()) * 1000))
        if budget > 0:  # Playwright reads 0 as "no timeout"
            with suppress(Exception):
                await page.wait_for_load_state("networkidle", timeout=budget)
        if then:
            await then(page)

    return action


def _adapt(opts: ScrapeOptions, url: str) -> dict[str, Any]:
    """Map unified ScrapeOptions to AsyncStealthySession kwargs.

        Supported StealthSession kwargs used:
          useragent    — from opts.user_agent
          extra_headers — from opts.custom_headers + Accept-Language
          cookies       — Playwright cookie list scoped to ``url``
          timeout       — from opts.timeout_s (converted to ms)
          wait          — from opts.wait_ms
          wait_selector — from opts.wait_for_selector
          network_idle  — True for opts.wait_until == "networkidle"; when unset,
                          ``_settle`` waits at most ``_IDLE_MS``

    ai-utils parity (SCRAPEFOLD-26), ``get_content_scrapling(stealth=True)``:
      matched  — StealthyFetcher, headless (default)
      differs  — network idle wait is capped (SCRAPEFOLD-96); timeout is
                 ``opts.timeout_s`` (ai-utils: 30 s); the page HTML is
                 read from ``response.html_content``; HTTP >= 400 is returned
                 with ``status_code`` for the router to judge instead of a
                 hard failure.
    """
    kwargs: dict[str, Any] = {}

    # user_agent and cookies go to dedicated SDK kwargs, not into the
    # headers dict — opt out of include_user_agent/include_cookies here.
    headers = build_target_headers(opts, include_cookies=False, include_user_agent=False)
    if headers:
        kwargs["extra_headers"] = headers

    if opts.user_agent:
        kwargs["useragent"] = opts.user_agent

    if opts.cookies:
        kwargs["cookies"] = cookies_to_playwright_list(opts.cookies, url)

    if opts.wait_ms != _DEFAULT_OPTS.wait_ms:
        kwargs["wait"] = opts.wait_ms

    if opts.wait_for_selector:
        kwargs["wait_selector"] = opts.wait_for_selector

    # scrapling's own network_idle waits the whole timeout on pages that keep polling
    # (Amazon, Walmart) and the loaded page is lost. No wait at all loses pages whose
    # JS check needs a few seconds (DataDome, Anubis). So cap it (SCRAPEFOLD-96).
    # An explicit wait_until or scrapling_network_idle decides instead of the cap.
    if opts.wait_until == "networkidle":
        kwargs["network_idle"] = True
    if headed():
        kwargs["headless"] = False

    # Always forward the scrapefold timeout so scrapling's internal 30s
    # default cannot win silently — even when timeout_s matches our default.
    kwargs["timeout"] = opts.timeout_s * 1000  # StealthSession expects ms

    # Unified proxy → StealthSession's `proxy` (the exit the rotation pool
    # threads in). An explicit scrapling_proxy in extra still overrides it.
    if opts.proxy:
        kwargs["proxy"] = opts.proxy

    kwargs.update(strip_extra_prefix(opts.extra, "scrapling_stealth_"))
    kwargs.update(strip_extra_prefix(opts.extra, "scrapling_"))
    # StealthyFetcher also accepted this legacy alias.
    if "custom_config" in kwargs and not kwargs.get("selector_config"):
        kwargs["selector_config"] = kwargs.pop("custom_config")
    if "network_idle" not in kwargs:
        kwargs["page_action"] = _settle(
            opts.timeout_s, kwargs.get("wait", 0), kwargs.get("page_action")
        )
    return kwargs


class ScraplingStealthEngine(ScrapeEngine):
    """Scrapling stealth (Playwright-based) engine.

    Uses ``AsyncStealthySession`` which runs a full Chromium browser with stealth
    patches to evade bot detection. Free to use — no API key required.

    The SDK (scrapling) is lazy-imported so that importing scrapefold doesn't
    require it to be installed.
    """

    NAME = "scrapling_stealth"
    REQUIRES_MODULES = ("scrapling", "playwright")
    CAPABILITIES = EngineCapabilities(
        js_rendering=True,
        stealth=True,
        screenshot=False,
        estimated_cost_usd=0.0,
        billing_unit="call",
        requires_api_key=False,
        proxy_type="datacenter",
        output_native_markdown=False,
        default_timeout_s=60,
        avg_response_mb_estimate=15.0,  # full browser session
    )
    SUPPORTED_OPTIONS = frozenset(
        {
            "language",
            "render_js",
            "wait_until",
            "wait_ms",
            "wait_for_selector",
            "user_agent",
            "custom_headers",
            "cookies",
            "output_format",
            "timeout_s",
            "proxy",
            "extra",
        }
    )

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        kwargs = _adapt(opts, url)  # first: its deadline must include the slow cold import
        session_cls = _load_stealth_session()

        logger.debug("scrapling_stealth fetch url=%s kwargs=%s", url, list(kwargs))

        # SCRAPEFOLD-6: cancelling SDK startup before it stores the driver
        # handle strands Node. Only navigation should be interruptible.
        session = session_cls(**kwargs)
        try:
            await _finish(session.start())
            response = await session.fetch(url)
        finally:
            await _finish(session.close())

        html = str(response.html_content)
        text, markdown = html_to_both(html, base_url=url)

        return ScrapeResult(
            url=url,
            text=text,
            markdown=markdown,
            html=html,
            engine=self.NAME,
            elapsed_ms=0,  # base class patches this
            cost_usd=0.0,
            meta={"status_code": getattr(response, "status", None)},
        )


__all__ = ["ScraplingStealthEngine", "_adapt"]
