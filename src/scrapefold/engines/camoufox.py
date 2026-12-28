"""Camoufox engine for scrapefold.

Camoufox — free, open-source anti-detect browser built on Firefox for web
scraping and AI agents. Its stealth patches live at the browser source level
(not injected JS), so it passes Cloudflare / reCAPTCHA / fingerprinting tests
that a patched Chromium leaks on. A drop-in Playwright browser. No API key.

Camoufox is scrapefold's only Firefox-based stealth path — every other stealth
engine (scrapling_stealth, pydoll, cloakbrowser) is Chromium-based, so Camoufox
gives the ladder fingerprint diversity a second Chromium never would.

SDK: camoufox (install with ``pip install scrapefold[camoufox]`` or
     ``pip install 'camoufox[geoip]>=0.4'``). The Firefox build is downloaded
     separately via ``python -m camoufox fetch``. Launches disable usage telemetry
     when supported. Set ``extra={"camoufox_telemetry": True}`` to opt in.

The SDK is lazy-imported inside ``_fetch`` so that importing scrapefold does
NOT require camoufox to be installed.

Introspected surface (camoufox 0.5.x):
  AsyncCamoufox(**launch_options) — async context manager yielding a Playwright
      ``Browser``. Key launch options: headless, humanize, locale, proxy, os,
      geoip, block_images, fingerprint. Extra options pass through via the
      ``camoufox_*`` prefix on ``opts.extra``.
  The returned Browser is a standard Playwright object: new_context / new_page /
      goto / content / screenshot / wait_for_selector.

Unsupported options (stripped at the base-class boundary, never reach ``_fetch``):

- ``user_agent``: Camoufox derives the User-Agent from a coherent generated
  fingerprint. Overriding it desyncs the fingerprint and defeats the stealth
  that is the whole reason to use Camoufox, so it is intentionally dropped.
  Pass ``extra={"camoufox_os": "windows"}`` / a ``camoufox_fingerprint`` to
  steer the identity instead.
"""

from __future__ import annotations

import base64
import logging
import sys
from importlib import import_module
from inspect import signature
from typing import Any

from scrapefold.engines._cli import check_redirect_scope
from scrapefold.engines.base import EngineCapabilities, ScrapeEngine
from scrapefold.html_to_text import html_to_both
from scrapefold.options import (
    ScrapeOptions,
    build_target_headers,
    cookies_to_playwright_list,
    strip_extra_prefix,
)
from scrapefold.result import ScrapeResult

_DEFAULT_OPTS = ScrapeOptions()

logger = logging.getLogger(__name__)

# Module-level reference populated lazily on first use.
# Tests monkeypatch: patch("scrapefold.engines.camoufox.AsyncCamoufox", mock_cls)
AsyncCamoufox: Any = None


def _load_sdk() -> Any:
    """Return the AsyncCamoufox class, importing camoufox on first call.

    Raises ImportError with an installation hint if camoufox is missing.
    """
    global AsyncCamoufox
    if AsyncCamoufox is not None:
        return AsyncCamoufox
    try:
        from camoufox.async_api import AsyncCamoufox as _AsyncCamoufox  # lazy
    except ImportError as exc:
        raise ImportError(
            "camoufox is required for CamoufoxEngine. "
            "Install it with: pip install 'camoufox[geoip]>=0.4' "
            "then: python -m camoufox fetch"
        ) from exc
    AsyncCamoufox = _AsyncCamoufox
    return AsyncCamoufox


def _browser_executable() -> str:
    """Resolve the paired build without letting launch start an uncancellable download."""
    try:
        pkg = import_module("camoufox.pkgman")
        manager = getattr(pkg, "PKGMAN", None)
        if manager is not None:
            resolve = manager.browser_path
            flag = manager.multiversion.compat_flag
        else:
            resolve = pkg.camoufox_path
            try:
                flag = import_module("camoufox.multiversion").COMPAT_FLAG
            except ModuleNotFoundError:  # 0.4 predates versioned installs
                flag = None
        # The 0.5 resolver removes unmarked installs even with downloads disabled.
        if flag is not None and not flag.exists():
            raise FileNotFoundError
        root = resolve(download_if_missing=False)
        if not root:
            raise FileNotFoundError
        if "browser_path" in signature(pkg.launch_path).parameters:
            return str(pkg.launch_path(browser_path=root))
        # 0.4 launch_path() would repeat resolution with downloads enabled.
        if pkg.OS_NAME == "mac":
            root = root / "Camoufox.app/Contents/Resources"
        executable = root / pkg.LAUNCH_FILE[pkg.OS_NAME]
        if not executable.is_file():
            raise FileNotFoundError
        return str(executable)
    except Exception as exc:
        raise FileNotFoundError(
            "Camoufox browser unavailable. Run python -m camoufox fetch"
        ) from exc


def _adapt_launch(opts: ScrapeOptions) -> dict[str, Any]:
    """Map unified ScrapeOptions to AsyncCamoufox launch kwargs.

    Base: headless + humanize (human-like cursor movement). ``language`` maps
    to Firefox ``locale``. The unified ``proxy`` maps to Camoufox's Playwright
    ``proxy`` dict (this is the exit the rotation pool threads in). Any
    ``camoufox_*`` key in ``opts.extra`` (e.g. ``camoufox_proxy``,
    ``camoufox_os``, ``camoufox_geoip``) passes through and wins over ``proxy``.
    """
    # Playwright's 30 s launch window failed on a loaded host; follow the scrape timeout.
    kwargs: dict[str, Any] = {
        "headless": True,
        "humanize": True,
        "timeout": max(opts.timeout_s, 30) * 1000,
    }

    if opts.language:
        kwargs["locale"] = opts.language

    if opts.proxy:
        kwargs["proxy"] = {"server": opts.proxy}

    # camoufox_* passthrough is applied last so an explicit camoufox_proxy
    # (which may carry username/password) overrides the unified single proxy.
    kwargs.update(strip_extra_prefix(opts.extra, "camoufox_"))
    return kwargs


class CamoufoxEngine(ScrapeEngine):
    """Camoufox anti-detect Firefox engine (Playwright-driven).

    Runs a stealth-patched Firefox whose fingerprint is coherent at the source
    level, clearing anti-bot walls that leak on patched-Chromium engines. Free
    to use — no API key required.

    The SDK (camoufox) is lazy-imported so that importing scrapefold doesn't
    require it to be installed.
    """

    NAME = "camoufox"
    REQUIRES_MODULES = ("camoufox",)
    CAPABILITIES = EngineCapabilities(
        js_rendering=True,
        stealth=True,
        screenshot=True,
        crawl_native=False,
        estimated_cost_usd=0.0,
        billing_unit="call",
        requires_api_key=False,
        proxy_type="datacenter",
        avg_response_mb_estimate=15.0,  # full browser session
        output_native_markdown=False,
        default_timeout_s=60,
    )
    SUPPORTED_OPTIONS = frozenset(
        {
            "language",
            "render_js",
            "wait_ms",
            "wait_for_selector",
            "wait_until",
            "custom_headers",
            "cookies",
            "output_format",
            "take_screenshot",
            "timeout_s",
            "proxy",
            "extra",
        }
    )

    def __init__(self, api_key: str | None = None) -> None:
        # No API key needed; accept it for interface consistency only.
        super().__init__(api_key)

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        """Drive a stealth Firefox via Camoufox and return the rendered page."""
        camoufox_cls = _load_sdk()
        launch_kwargs = _adapt_launch(opts)
        if not launch_kwargs.get("executable_path"):
            launch_kwargs["executable_path"] = _browser_executable()
        # Older launchers forward unknown options directly to Playwright.
        if hasattr(sys.modules.get("camoufox.async_api"), "telemetry"):
            launch_kwargs.setdefault("telemetry", False)
        else:
            launch_kwargs.pop("telemetry", None)

        logger.debug("camoufox fetch url=%s launch=%s", url, list(launch_kwargs))

        async with camoufox_cls(**launch_kwargs) as browser:
            return await fetch_playwright_page(self.NAME, await browser.new_context(), url, opts)


async def fetch_playwright_page(
    engine: str, context: Any, url: str, opts: ScrapeOptions
) -> ScrapeResult:
    """Read one page in a browser-owned context, preserving its fingerprint.

    Playwright | ScrapeOptions | Default
    add_cookies / set_extra_http_headers | cookies / language + custom_headers | none
    goto | wait_until, timeout_s | domcontentloaded, 60 s
    wait_for_timeout / wait_for_selector | wait_ms / wait_for_selector | 5000 / none
    screenshot | take_screenshot | false
    """
    headers = build_target_headers(opts, include_cookies=False, include_user_agent=False)
    if opts.cookies:
        await context.add_cookies(cookies_to_playwright_list(opts.cookies, url))

    page = await context.new_page()

    if headers:
        await page.set_extra_http_headers(headers)

    response = await page.goto(
        url,
        timeout=opts.timeout_s * 1000,  # Playwright expects ms
        wait_until=opts.wait_until,
    )

    if opts.wait_ms and opts.wait_ms > 0:
        await page.wait_for_timeout(opts.wait_ms)

    if opts.wait_for_selector:
        try:
            await page.wait_for_selector(opts.wait_for_selector, timeout=opts.timeout_s * 1000)
        except Exception:  # missing selector isn't fatal — return what rendered
            logger.debug("%s wait_for_selector timed out: %s", engine, opts.wait_for_selector)

    final_url = page.url or url
    check_redirect_scope(engine, final_url, opts.extra)
    html = await page.content()

    screenshot_b64: str | None = None
    if opts.take_screenshot:
        png = await page.screenshot()
        screenshot_b64 = base64.b64encode(png).decode("ascii")

    text, markdown = html_to_both(html, base_url=final_url)

    return ScrapeResult(
        url=url,
        text=text,
        markdown=markdown,
        html=html,
        engine=engine,
        elapsed_ms=0,  # base class patches this
        cost_usd=0.0,
        screenshot_b64=screenshot_b64,
        meta={
            "status_code": response.status if response is not None else None,
            "headers": response.headers if response is not None else {},
            "final_url": final_url,
        },
    )


__all__ = ["CamoufoxEngine", "_adapt_launch"]
