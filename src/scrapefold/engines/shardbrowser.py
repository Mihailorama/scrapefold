"""ShardBrowser (ProxyShard/ShardBrowser) via the ShardX runtime and Patchright.

Native option | ScrapeOptions | Default
--fingerprint-profile | SDK-generated temporary profile | fresh per fetch
connect_over_cdp(no_defaults=True) | keep browser media settings | always
Playwright page options | same as Camoufox | see fetch_playwright_page
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from scrapefold.engines.base import ScrapeEngine
from scrapefold.engines.camoufox import CamoufoxEngine, fetch_playwright_page
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult


class ShardBrowserEngine(ScrapeEngine):
    NAME = "shardbrowser"
    REQUIRES_MODULES = ("shardx", "patchright")
    CAPABILITIES = replace(CamoufoxEngine.CAPABILITIES, proxy_type="none")
    SUPPORTED_OPTIONS = CamoufoxEngine.SUPPORTED_OPTIONS - {"proxy"}

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        from patchright.async_api import async_playwright
        from shardx import ShardX

        with TemporaryDirectory() as tmp:
            sdk = ShardX(profiles_dir=tmp)
            # Finish any downloads before creating files inside the temporary profile.
            await asyncio.to_thread(sdk.runtime.install)
            profile = sdk.create_profile()
            path = Path(tmp) / profile.id / "profile.json"
            proc = await asyncio.create_subprocess_exec(
                sdk.runtime.binary_path,
                "--headless=new",
                "--no-first-run",
                "--remote-debugging-port=0",
                f"--user-data-dir={tmp}",
                f"--fingerprint-profile={path}",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                marker = Path(tmp) / "DevToolsActivePort"
                while not marker.exists() or not marker.stat().st_size:
                    if proc.returncode is not None:
                        raise RuntimeError(f"ShardBrowser exited with {proc.returncode}")
                    await asyncio.sleep(0.05)
                port = int(marker.read_text().splitlines()[0])
                # ShardBrowser rejects the default media and viewport overrides.
                async with async_playwright() as pw:
                    browser = await pw.chromium.connect_over_cdp(
                        f"http://127.0.0.1:{port}", no_defaults=True
                    )
                    try:
                        return await fetch_playwright_page(
                            self.NAME, browser.contexts[0], url, opts
                        )
                    finally:
                        await browser.close()
            finally:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
