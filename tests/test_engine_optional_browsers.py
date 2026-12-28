"""Offline adapters and cleanup for the opt-in browsers (SCRAPEFOLD-95)."""

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from scrapefold import ScrapeOptions
from scrapefold.engines import get_engine
from scrapefold.engines._cli import run_cli
from scrapefold.engines.base import EngineError
from scrapefold.ladders import FREE_BROWSERS, OPT_IN_BROWSERS

URL = "https://example.com/"


def test_free_browser_inventory(monkeypatch):
    monkeypatch.setattr("scrapefold.engines.base.find_spec", lambda _: None)
    monkeypatch.setattr("scrapefold.engines.moli.resolve_binary", lambda *_: None)
    for name in FREE_BROWSERS:
        engine = get_engine(name)()
        assert name == engine.NAME
        assert engine.CAPABILITIES.js_rendering
        assert not engine.CAPABILITIES.requires_api_key
        assert engine.CAPABILITIES.estimated_cost_usd == 0
        if name in OPT_IN_BROWSERS:
            assert not engine.is_available()


@pytest.mark.parametrize("name", ["clearcote", "shardbrowser", "fortress"])
@pytest.mark.parametrize("timeout", [False, True])
async def test_playwright_adapter(name, timeout, monkeypatch, sample_html):
    sdk = MagicMock()
    api = MagicMock()
    pw = api.async_playwright.return_value.__aenter__.return_value
    browser = AsyncMock()
    api.launch = AsyncMock(return_value=browser)
    pw.chromium.connect_over_cdp = AsyncMock(return_value=browser)
    if name == "clearcote":
        monkeypatch.setitem(sys.modules, "clearcote.async_api", api)
    elif name == "shardbrowser":
        monkeypatch.setitem(sys.modules, "shardx", sdk)
        monkeypatch.setitem(sys.modules, "patchright.async_api", api)
        sdk.ShardX.return_value.create_profile.return_value.id = "temporary"
        browser.contexts = [browser.new_context.return_value]
        proc = MagicMock(returncode=None, wait=AsyncMock())

        async def launch(*args, **kwargs):
            tmp = Path(sdk.ShardX.call_args.kwargs["profiles_dir"])
            assert f"--fingerprint-profile={tmp}/temporary/profile.json" in args
            (tmp / "DevToolsActivePort").write_text("12345\n/devtools/browser/mock")
            return proc

        monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    else:
        monkeypatch.setitem(sys.modules, "tillion_fortress", sdk)
        monkeypatch.setitem(sys.modules, "playwright.async_api", api)
    page = browser.new_context.return_value.new_page.return_value
    page.url = URL
    page.goto.return_value.status = 403
    page.goto.return_value.headers = {"server": "test"}
    page.content.return_value = sample_html
    page.screenshot.return_value = b"png"
    opts = ScrapeOptions(timeout_s=3, wait_ms=25, take_screenshot=True)
    engine = get_engine(name)()
    if timeout:
        page.goto.side_effect = TimeoutError
        with pytest.raises(EngineError, match="timeout"):
            await engine.scrape(URL, opts)
    else:
        result = await engine.scrape(URL, opts)
        assert result.engine == name and result.status_code == 403
        assert result.meta["headers"] == {"server": "test"}
        assert result.html == sample_html and "Hello" in result.text and result.markdown
        assert result.screenshot_b64 == "cG5n"
        page.wait_for_timeout.assert_awaited_once_with(25)
    page.goto.assert_awaited_once_with(URL, timeout=3000, wait_until="domcontentloaded")
    browser.close.assert_awaited_once()
    if name == "clearcote":
        assert api.launch.call_args.kwargs["cloud"] is False
        assert api.launch.call_args.kwargs["license_fallback"] is False
    elif name == "shardbrowser":
        pw.chromium.connect_over_cdp.assert_awaited_once_with(
            "http://127.0.0.1:12345", no_defaults=True
        )
        proc.kill.assert_called_once()
        proc.wait.assert_awaited_once()
        assert not Path(sdk.ShardX.call_args.kwargs["profiles_dir"]).exists()
    else:
        sdk.Fortress.return_value.close.assert_called_once()
        pw.chromium.connect_over_cdp.assert_awaited_once_with(sdk.Fortress.return_value.cdp_url)


async def test_moli(monkeypatch):
    run = AsyncMock(return_value=b'{"html":"<h1>Rendered</h1>","status":200,"headers":[]}')
    monkeypatch.setattr("scrapefold.engines.moli.run_cli", run)
    monkeypatch.setattr("scrapefold.engines.moli.resolve_binary", lambda *_: "moli")
    engine = get_engine("moli")()
    opts = ScrapeOptions(wait_for_selector="h1", wait_ms=100, timeout_s=5)
    result = await engine.scrape(URL, opts)
    assert result.engine == "moli" and result.status_code == 200
    assert "Rendered" in result.text and result.markdown and result.html
    args = run.await_args.args[0]
    assert args[args.index("--timeout-ms") + 1] == "5000"
    assert args[args.index("--wait-selector") + 1] == "h1"
    assert args[-2:] == ["--", URL]
    run.side_effect = TimeoutError
    with pytest.raises(EngineError, match="timeout"):
        await engine.scrape(URL, opts)


async def test_cli_outer_deadline_reaps_browser(monkeypatch):
    proc = MagicMock(returncode=None)
    proc.communicate = AsyncMock(side_effect=[asyncio.CancelledError, (b"", b"")])
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
    with pytest.raises(asyncio.CancelledError):
        await run_cli(["moli"], timeout_s=10)
    proc.kill.assert_called_once()
    assert proc.communicate.await_count == 2
