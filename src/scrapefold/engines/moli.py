"""Moli (lexmount/moli) standalone Rust browser. Install moli on PATH or set MOLI_BIN.

Native fetch option | ScrapeOptions | Default
--dump json | rendered HTML, response headers and status | always
--wait / --wait-selector | wait_until / wait_for_selector | domcontentloaded / none
--delay-ms / --timeout-ms | wait_ms / timeout_s | 5000 / 60000 ms
"""

from __future__ import annotations

import json

from scrapefold.engines._cli import check_redirect_scope, resolve_binary, run_cli
from scrapefold.engines.base import EngineCapabilities, ScrapeEngine
from scrapefold.html_to_text import html_to_both
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult


class MoliEngine(ScrapeEngine):
    NAME = "moli"
    CAPABILITIES = EngineCapabilities(js_rendering=True, requires_api_key=False)
    SUPPORTED_OPTIONS = frozenset(
        {
            "render_js",
            "wait_until",
            "wait_for_selector",
            "wait_ms",
            "timeout_s",
            "output_format",
            "extra",
        }
    )

    def is_installed(self) -> bool:
        return resolve_binary(None, "MOLI_BIN", "moli") is not None

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        binary = resolve_binary(None, "MOLI_BIN", "moli")
        if not binary:
            raise RuntimeError("moli binary not found on PATH (set MOLI_BIN)")
        args = [binary, "fetch", "--dump", "json", "--wait", opts.wait_until]
        args += ["--timeout-ms", str(int(opts.timeout_s * 1000)), "--delay-ms", str(opts.wait_ms)]
        if opts.wait_for_selector:
            args += ["--wait-selector", opts.wait_for_selector]
        data = json.loads(await run_cli([*args, "--", url], timeout_s=opts.timeout_s))
        final_url = data.get("final_url") or url
        check_redirect_scope(self.NAME, final_url, opts.extra)
        html = data["html"]
        text, markdown = html_to_both(html, base_url=final_url)
        return ScrapeResult(
            url=url,
            text=text,
            markdown=markdown,
            html=html,
            engine=self.NAME,
            elapsed_ms=0,
            meta={
                "status_code": data["status"],
                "final_url": final_url,
                "headers": {h["name"].lower(): h["value"] for h in data.get("headers", [])},
            },
        )
