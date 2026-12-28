"""Tilion Fortress, opt-in only. Read the Fortress Source Available License before use.

Native option | ScrapeOptions | Default
Fortress(port, extra_args) | isolated loopback port and temporary profile | per fetch
new_context(proxy) | proxy | none
Playwright page options | same as Camoufox | see fetch_playwright_page
"""

from __future__ import annotations

import asyncio
import socket
from tempfile import TemporaryDirectory

from scrapefold.engines.base import ScrapeEngine
from scrapefold.engines.camoufox import CamoufoxEngine, fetch_playwright_page
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult


class FortressEngine(ScrapeEngine):
    NAME = "fortress"
    # The published tilion-fortress 153 package spells its module with two l's.
    REQUIRES_MODULES = ("tillion_fortress", "playwright")
    CAPABILITIES = CamoufoxEngine.CAPABILITIES
    SUPPORTED_OPTIONS = CamoufoxEngine.SUPPORTED_OPTIONS

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        from playwright.async_api import async_playwright
        from tillion_fortress import Fortress

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with TemporaryDirectory() as tmp:
            fortress = Fortress(port=port, extra_args=[f"--user-data-dir={tmp}"])
            # A cancelled to_thread call can still launch after close() has returned.
            start = asyncio.create_task(asyncio.to_thread(fortress.start))
            try:
                try:
                    await asyncio.shield(start)
                except asyncio.CancelledError:
                    await start
                    raise
                async with async_playwright() as pw:
                    browser = await pw.chromium.connect_over_cdp(fortress.cdp_url)
                    try:
                        context = await browser.new_context(
                            proxy={"server": opts.proxy} if opts.proxy else None
                        )
                        return await fetch_playwright_page(self.NAME, context, url, opts)
                    finally:
                        await browser.close()
            finally:
                await asyncio.to_thread(fortress.close)
