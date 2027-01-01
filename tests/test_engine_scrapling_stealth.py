"""Tests for ScraplingStealthEngine.

All tests mock ``AsyncStealthySession`` — no real network calls, no browser needed.
Follows the offline-by-default golden rule.

SDK signatures pinned here (test 7 regression guard):
  AsyncStealthySession(**kwargs: Unpack[StealthSession]).fetch(url: str) -> Response
  Key StealthSession kwargs: useragent, extra_headers, cookies, timeout, wait,
      wait_selector, proxy
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from conftest import make_scrapling_response
from scrapefold.engines.base import EngineCapabilities, EngineError
from scrapefold.engines.scrapling_stealth import ScraplingStealthEngine
from scrapefold.options import ScrapeOptions

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_HTML = (
    "<html><head><title>Stealth Test</title></head>"
    "<body><h1>Hello Stealth</h1><p>works</p></body></html>"
)


def _make_response(html: str = _HTML, status: int = 200) -> MagicMock:
    return make_scrapling_response(html, status=status)


def _engine() -> ScraplingStealthEngine:
    return ScraplingStealthEngine()


@contextmanager
def _patch_session(response: MagicMock) -> Iterator[MagicMock]:
    session_cls = MagicMock(return_value=AsyncMock())
    session_cls.return_value.fetch.return_value = response
    with patch(
        "scrapefold.engines.scrapling_stealth._load_stealth_session", return_value=session_cls
    ):
        yield session_cls


# ---------------------------------------------------------------------------
# 1. Basic fetch success — all format slots populated, cost=0.0, engine name
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_basic_fetch_success() -> None:
    resp = _make_response()
    with _patch_session(resp):
        result = await _engine().scrape("https://example.com/")

    assert result.engine == "scrapling_stealth"
    assert result.html == _HTML
    assert "Hello Stealth" in result.text
    assert "Hello Stealth" in result.markdown
    assert result.cost_usd == 0.0


@pytest.mark.parametrize("stage", ["start", "fetch", "close"])
async def test_cancellation_drains_driver(stage: str) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    finished = False

    async def block(*args: object) -> None:
        nonlocal finished
        entered.set()
        await release.wait()
        finished = True

    with _patch_session(_make_response()) as session_cls:
        session = session_cls.return_value
        getattr(session, stage).side_effect = block
        task = asyncio.create_task(_engine().scrape("https://example.com/"))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        if stage != "fetch":
            await asyncio.sleep(0)
            assert not task.done()
            task.cancel()  # A second cancellation must not interrupt cleanup.
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        assert finished == (stage != "fetch")
        session.close.assert_awaited_once()
        if stage == "start":
            session.fetch.assert_not_awaited()


# ---------------------------------------------------------------------------
# 2. user_agent → useragent kwarg forwarded to AsyncStealthySession
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_user_agent_forwarded() -> None:
    resp = _make_response()
    with _patch_session(resp) as session_cls:
        opts = ScrapeOptions(user_agent="MyBot/1.0")
        await _engine().scrape("https://example.com/", opts)

    call_kwargs = session_cls.call_args[1]
    assert call_kwargs.get("useragent") == "MyBot/1.0"


# ---------------------------------------------------------------------------
# 3. cookies dict forwarded to AsyncStealthySession
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_cookies_converted_to_playwright_format() -> None:
    """Cookies must reach Playwright as a list of objects scoped to the URL,
    not as a raw dict (Playwright's add_cookies rejects raw dicts)."""
    resp = _make_response()
    target = "https://example.com/dashboard"

    with _patch_session(resp) as session_cls:
        opts = ScrapeOptions(cookies={"session": "abc", "lang": "en"})
        await _engine().scrape(target, opts)

    cookies = session_cls.call_args[1].get("cookies")
    assert isinstance(cookies, list)
    assert {"name": "session", "value": "abc", "url": target} in cookies
    assert {"name": "lang", "value": "en", "url": target} in cookies


# ---------------------------------------------------------------------------
# 4. custom_headers forwarded via extra_headers
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_custom_headers_forwarded() -> None:
    resp = _make_response()
    with _patch_session(resp) as session_cls:
        opts = ScrapeOptions(custom_headers={"X-Token": "my-token"})
        await _engine().scrape("https://example.com/", opts)

    call_kwargs = session_cls.call_args[1]
    extra_headers = call_kwargs.get("extra_headers") or {}
    assert extra_headers.get("X-Token") == "my-token"


# ---------------------------------------------------------------------------
# 5. Unsupported option (country) does NOT crash
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_unsupported_options_dropped() -> None:
    resp = _make_response()
    with _patch_session(resp):
        opts = ScrapeOptions(country="ru")
        # Must not raise — country is silently dropped
        result = await _engine().scrape("https://example.com/", opts)

    assert result.engine == "scrapling_stealth"


# ---------------------------------------------------------------------------
# 6. SDK exception → EngineError with correct engine name
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_sdk_exception_wrapped_in_engine_error() -> None:
    with _patch_session(_make_response()) as session_cls, pytest.raises(EngineError) as exc_info:
        session_cls.return_value.fetch.side_effect = RuntimeError("browser crashed")
        await _engine().scrape("https://example.com/")

    assert exc_info.value.engine == "scrapling_stealth"
    assert "browser crashed" in exc_info.value.message


# ---------------------------------------------------------------------------
# 7. Regression guard — pin the exact kwargs the engine passes to scrapling
#    Uses pytest.importorskip so it is SKIPPED when scrapling is not installed.
# ---------------------------------------------------------------------------


def test_regression_kwargs_match_sdk_signature() -> None:
    import inspect

    session = pytest.importorskip("scrapling.fetchers").AsyncStealthySession
    assert "kwargs" in inspect.signature(session).parameters
    assert "url" in inspect.signature(session.fetch).parameters
    for method in (session.start, session.fetch, session.close):
        assert inspect.iscoroutinefunction(method)

    # Pin the StealthSession fields our engine uses
    from scrapling.engines._browsers._types import StealthSession

    annotations = getattr(StealthSession, "__annotations__", {})
    for field in ("useragent", "extra_headers", "cookies", "timeout", "wait", "wait_selector"):
        assert field in annotations, f"StealthSession missing field {field!r}"


# ---------------------------------------------------------------------------
# 8. is_available() is with installed SDK (no API key required)
# ---------------------------------------------------------------------------


def test_is_available_true(installed_sdk: None) -> None:
    eng = ScraplingStealthEngine()
    assert eng.is_available() is True

    eng_no_key = ScraplingStealthEngine(api_key=None)
    assert eng_no_key.is_available() is True


# ---------------------------------------------------------------------------
# 9. wait_ms forwarded as `wait` kwarg
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_wait_ms_forwarded() -> None:
    resp = _make_response()
    with _patch_session(resp) as session_cls:
        opts = ScrapeOptions(wait_ms=3000)
        await _engine().scrape("https://example.com/", opts)

    call_kwargs = session_cls.call_args[1]
    assert call_kwargs.get("wait") == 3000


@pytest.mark.anyio
async def test_timeout_forwarded_even_at_default() -> None:
    """Regression: scrapling's 30s default must not silently override scrapefold's
    60s when the caller uses ``ScrapeOptions()`` defaults — timeout is ALWAYS
    forwarded as ms.
    """
    resp = _make_response()
    with _patch_session(resp) as session_cls:
        await _engine().scrape("https://example.com/", ScrapeOptions())

    assert session_cls.call_args[1].get("timeout") == ScrapeOptions().timeout_s * 1000


# ---------------------------------------------------------------------------
# 10. wait_for_selector forwarded as `wait_selector`
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_wait_for_selector_forwarded() -> None:
    resp = _make_response()
    with _patch_session(resp) as session_cls:
        opts = ScrapeOptions(wait_for_selector=".content")
        await _engine().scrape("https://example.com/", opts)

    call_kwargs = session_cls.call_args[1]
    assert call_kwargs.get("wait_selector") == ".content"


# ---------------------------------------------------------------------------
# 11. CAPABILITIES: js_rendering=True, stealth=True, requires_api_key=False
# ---------------------------------------------------------------------------


def test_capabilities_declared_correctly() -> None:
    caps: EngineCapabilities = ScraplingStealthEngine.CAPABILITIES
    assert caps.js_rendering is True
    assert caps.stealth is True
    assert caps.requires_api_key is False
    assert caps.estimated_cost_usd == pytest.approx(0.0)
    assert caps.default_timeout_s == 60


# ---------------------------------------------------------------------------
# Unified proxy → scrapling StealthSession proxy kwarg (rotation pool exit)
# ---------------------------------------------------------------------------


def test_unified_proxy_maps_to_scrapling_proxy_kwarg() -> None:
    from scrapefold.engines.scrapling_stealth import _adapt

    kwargs = _adapt(ScrapeOptions(proxy="http://user:pass@host:8000"), "https://example.com/")
    assert kwargs["proxy"] == "http://user:pass@host:8000"


def test_scrapling_proxy_in_supported_options() -> None:
    assert "proxy" in ScraplingStealthEngine.SUPPORTED_OPTIONS


@pytest.mark.anyio
async def test_network_idle_wait_is_capped() -> None:
    """SCRAPEFOLD-96: pages that keep polling never go idle and used to time out."""
    with _patch_session(_make_response()) as session_cls:
        await _engine().scrape("https://example.com/", ScrapeOptions())
        kwargs = session_cls.call_args[1]
        assert "network_idle" not in kwargs
        page = MagicMock()
        page.wait_for_load_state = AsyncMock(side_effect=TimeoutError)
        await kwargs["page_action"](page)  # a page that never goes idle is kept
        page.wait_for_load_state.assert_awaited_once_with("networkidle", timeout=10_000)

        await _engine().scrape("https://example.com/", ScrapeOptions(wait_until="networkidle"))
        assert session_cls.call_args[1]["network_idle"] is True
        assert "page_action" not in session_cls.call_args[1]


@pytest.mark.anyio
async def test_network_idle_wait_leaves_time_to_read_the_page() -> None:
    from scrapefold.engines.scrapling_stealth import _adapt

    async def waited(**opts: object) -> MagicMock:
        page = MagicMock()
        page.wait_for_load_state = AsyncMock(side_effect=TimeoutError)
        await _adapt(ScrapeOptions(**opts), "https://example.com/")["page_action"](page)
        return page.wait_for_load_state

    assert 2_000 < (await waited(timeout_s=8)).await_args.kwargs["timeout"] <= 3_000
    (await waited(timeout_s=8, wait_ms=7_000)).assert_not_awaited()

    own = AsyncMock()
    (await waited(extra={"scrapling_page_action": own})).assert_awaited_once()
    own.assert_awaited_once()


@pytest.mark.anyio
async def test_cold_import_counts_against_the_network_idle_wait() -> None:
    import time

    session_cls = MagicMock(side_effect=RuntimeError("stop"))

    def slow_import() -> MagicMock:
        time.sleep(0.3)
        return session_cls

    with (
        patch("scrapefold.engines.scrapling_stealth._load_stealth_session", slow_import),
        pytest.raises(Exception, match="stop"),
    ):
        await _engine().scrape("https://example.com/", ScrapeOptions(timeout_s=8))
    page = MagicMock()
    page.wait_for_load_state = AsyncMock()
    await session_cls.call_args[1]["page_action"](page)
    assert page.wait_for_load_state.await_args.kwargs["timeout"] <= 2_700


@pytest.mark.parametrize("prefix", ["scrapling_", "scrapling_stealth_"])
def test_network_idle_override_turns_the_wait_off(prefix: str) -> None:
    from scrapefold.engines.scrapling_stealth import _adapt

    kwargs = _adapt(ScrapeOptions(extra={f"{prefix}network_idle": False}), "https://example.com/")
    assert kwargs["network_idle"] is False
    assert "page_action" not in kwargs
