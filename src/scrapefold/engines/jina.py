"""JinaEngine — Jina AI Reader-based scrape engine.

Uses the free (or keyed) Jina Reader endpoint at https://r.jina.ai/<url>.
Returns markdown natively, making it ideal for clean content extraction.
Server-side JS rendering is included. No proxy, no stealth.

Free tier is rate-limited; supply JINA_API_KEY (or its alias JINAAI_API_KEY,
the name ai-utils uses) for higher rate limits.

ai-utils parity (SCRAPEFOLD-26): ai-utils sends ``GET r.jina.ai/<url>`` with
only an ``Authorization: Bearer`` header and returns the body as-is; this
engine's default request is the same. Differences: no ``Authorization`` header
is sent without a key, redirects are followed,
the timeout is ``opts.timeout_s`` (ai-utils: 30 s), and HTTP 429/503 raise
structured provider errors for retry. Other non-200 bodies are
returned with its ``status_code`` for the router to judge (ai-utils returns
"Jina failed").
"""

from __future__ import annotations

import base64
import logging
import os
import re

import httpx

from scrapefold.crawler.polite import pace_provider
from scrapefold.engines.base import EngineCapabilities, EngineError, ScrapeEngine
from scrapefold.html_to_text import html_to_both, markdown_to_text
from scrapefold.options import ScrapeOptions, strip_extra_prefix
from scrapefold.result import ScrapeResult

logger = logging.getLogger(__name__)

_READER_BASE = "https://r.jina.ai/"

# Jina extra keys that map to specific well-known headers (not generic transform)
_KNOWN_EXTRA_KEYS: dict[str, str] = {
    "jina_engine": "X-Engine",
    "jina_timeout": "X-Timeout",
    "jina_no_cache": "X-No-Cache",
    "jina_with_links_summary": "X-With-Links-Summary",
    "jina_with_images_summary": "X-With-Images-Summary",
}


def _adapt_headers(opts: ScrapeOptions, api_key: str | None) -> dict[str, str]:
    """Build the request headers for the Jina Reader call.

    Translates unified ScrapeOptions fields and ``opts.extra["jina_*"]``
    entries into Jina-specific request headers.
    """
    headers: dict[str, str] = {}

    # Authorization — only when a key is available
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    # Output format / screenshot — take_screenshot wins over output_format
    if opts.take_screenshot:
        headers["X-Return-Format"] = "screenshot"
    elif opts.output_format and opts.output_format != "auto":
        headers["X-Return-Format"] = opts.output_format

    # Localization
    if opts.language:
        headers["Accept-Language"] = opts.language

    # Known jina_* keys map to specific X-* headers; unknown ones use the
    # generic snake-to-kebab transform: jina_foo_bar -> X-Foo-Bar.
    for suffix, value in strip_extra_prefix(opts.extra, "jina_").items():
        if suffix == "keyless":
            continue
        full_key = f"jina_{suffix}"
        if full_key in _KNOWN_EXTRA_KEYS:
            headers[_KNOWN_EXTRA_KEYS[full_key]] = (
                str(value).lower() if isinstance(value, bool) else str(value)
            )
        else:
            header_name = "X-" + "-".join(word.capitalize() for word in suffix.split("_"))
            headers[header_name] = str(value)

    # Caller-provided custom headers override anything we set above
    if opts.custom_headers:
        headers.update(opts.custom_headers)

    if opts.extra.get("jina_keyless"):
        headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
    return headers


class JinaEngine(ScrapeEngine):
    """Jina AI Reader scrape engine.

    Fetches pages via ``https://r.jina.ai/<url>`` — a free (or keyed) endpoint
    that renders JS server-side and returns clean markdown by default.

    Strong markdown quality; preferred when the target is not anti-bot-protected
    and clean, structured content is needed.
    """

    NAME = "jina"
    # https://jina.ai/en-US/api-dashboard/rate-limit/ (Reader, standard keys)
    KEYED_INTERVAL_S = 60 / 500
    KEYLESS_INTERVAL_S = 60 / 20
    CAPABILITIES = EngineCapabilities(
        js_rendering=True,
        stealth=False,
        screenshot=True,
        estimated_cost_usd=0.0,
        billing_unit="call",
        requires_api_key=False,
        proxy_type="none",
        free_tier=True,
        output_native_markdown=True,
        default_timeout_s=60,
        avg_response_mb_estimate=0.5,  # markdown payload
    )
    SUPPORTED_OPTIONS = frozenset(
        {
            "language",
            "polite_state_dir",
            "polite_max_wait_s",
            "output_format",
            "take_screenshot",
            "custom_headers",
            "timeout_s",
            "extra",
        }
    )

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("JINA_API_KEY") or os.getenv("JINAAI_API_KEY"))

    def is_available(self) -> bool:
        # Override: Jina works WITHOUT api_key (free tier)
        return True

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        """Fetch *url* via the Jina Reader and return a ``ScrapeResult``."""
        headers = _adapt_headers(opts, self.api_key)
        return_format = headers.get("X-Return-Format", "markdown")

        async with httpx.AsyncClient(
            timeout=float(opts.timeout_s),
            follow_redirects=True,
        ) as client:
            keyed = bool(httpx.Headers(headers).get("authorization"))
            await pace_provider(
                self.NAME if keyed else "jina-keyless",
                self.KEYED_INTERVAL_S if keyed else self.KEYLESS_INTERVAL_S,
                opts,
            )
            # Do NOT urlencode the target URL — Jina expects it literal in the path
            response = await client.get(_READER_BASE + url, headers=headers)

        if response.status_code in (429, 503):
            raise EngineError.from_response(self.NAME, response, f"HTTP {response.status_code}")

        text_out: str
        markdown_out: str
        html_out: str | None = None
        json_out: dict | list | None = None  # type: ignore[type-arg]
        screenshot_b64: str | None = None

        if return_format == "screenshot":
            screenshot_b64 = base64.b64encode(response.content).decode()
            text_out = ""
            markdown_out = ""

        elif return_format == "html":
            html_out = response.text
            text_out, markdown_out = html_to_both(html_out, base_url=url)

        elif return_format == "json":
            # Let JSON decode errors propagate — the base class wraps them
            # in EngineError so the router can escalate.
            json_out = response.json()
            text_out = str(json_out)
            markdown_out = text_out

        elif return_format == "text":
            text_out = response.text
            markdown_out = response.text
            html_out = None

        else:
            # Default: "markdown" (also covers omitted X-Return-Format, i.e. auto)
            markdown_out = response.text
            html_out = None
            text_out = markdown_to_text(markdown_out)

        meta: dict[str, object] = {"status_code": response.status_code}
        if response.status_code == 200:
            warning = re.search(
                r"^[ \t]*Warning:\s*(?:Target URL returned error\s+(\d{3})|[^\n]*CAPTCHA)",
                markdown_out[:2048],
                re.I | re.M,
            )
            if warning:
                meta["target_warning"] = f"HTTP {warning[1]}" if warning[1] else "CAPTCHA"
                if warning[1]:
                    meta["target_status_code"] = int(warning[1])
        return ScrapeResult(
            url=url,
            text=text_out,
            markdown=markdown_out,
            html=html_out,
            json=json_out,
            screenshot_b64=screenshot_b64,
            engine=self.NAME,
            elapsed_ms=0,  # base class fills this in
            cost_usd=0.0,
            meta=meta,
        )


__all__ = ["JinaEngine"]
