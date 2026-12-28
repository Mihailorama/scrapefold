"""Clearcote open Chromium build (clearcotelabs/clearcote-browser).

Native launch option | ScrapeOptions | Default
proxy | proxy | none
headless / cloud / license_fallback | fixed | true / false / false
Playwright page options | same as Camoufox | see fetch_playwright_page
"""

from __future__ import annotations

from scrapefold.engines.base import ScrapeEngine
from scrapefold.engines.camoufox import CamoufoxEngine, fetch_playwright_page
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult


class ClearcoteEngine(ScrapeEngine):
    NAME = "clearcote"
    REQUIRES_MODULES = ("clearcote",)
    CAPABILITIES = CamoufoxEngine.CAPABILITIES
    SUPPORTED_OPTIONS = CamoufoxEngine.SUPPORTED_OPTIONS

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        from clearcote.async_api import launch

        browser = await launch(
            headless=True, cloud=False, license_fallback=False, quiet=True, proxy=opts.proxy
        )
        try:
            return await fetch_playwright_page(self.NAME, await browser.new_context(), url, opts)
        finally:
            await browser.close()
