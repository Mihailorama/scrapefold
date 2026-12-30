"""Firecrawl engine for scrapefold.

Firecrawl SaaS — paid, JS-rendering, returns markdown natively.
Uses the /scrape endpoint for single-URL fetches.

Cost: ~$0.001 per call.
SDK: firecrawl-py (install with ``pip install scrapefold[firecrawl]``).

The SDK is lazy-imported inside ``_fetch`` so that importing scrapefold does
NOT require firecrawl-py to be installed.

ai-utils parity (SCRAPEFOLD-26), whole-site (``get_content_firecrawl(
entireWebsite=True)``). ai-utils starts one Firecrawl crawl job; scrapefold's
``crawl_site`` discovers URLs itself and calls ``/scrape`` per page. To match
ai-utils' crawl, pass ``ScrapeOptions(engines=("firecrawl",),
max_pages=<entireWebsiteLimit>, max_depth=5, main_content=True,
wait_ms=4000, strip_boilerplate=False)``:

  limit                         -> max_pages (ai-utils: urlsLimitForWholeWebsite)
  maxDepth=5                    -> max_depth=5 (scrapefold default 3)
  onlyMainContent=True          -> main_content=True -> only_main_content
  waitFor=4000                  -> wait_ms=4000
  allowExternalContentLinks     -> not followed; crawl_site stays on the host
  replaceAllPathsWithAbsolutePaths, generateImgAltText, returnOnlyUrls
                                -> no equivalent (v0 crawl options)
  output                        -> ai-utils concatenates each page's markdown;
                                   crawl_site writes one stitched file
  (no cross-page dedup)         -> strip_boilerplate=False (crawl_site drops
                                   blocks repeated across pages by default)

Single-page ``/scrape`` (not part of the whole-site parity): ai-utils always
sends ``onlyMainContent=False``, ``proxy="stealth"``, ``maxAge=172800000``,
``waitFor=5000``, ``timeout=30000`` and ``formats=[markdown, html, rawHtml]``.
Here ``onlyMainContent`` is left to Firecrawl's default (true) unless
``main_content=True`` (pass ``firecrawl_only_main_content=False`` for a full
page), the proxy
follows ``opts.stealth``, ``wait_for`` is sent only when ``wait_ms`` differs
from the default, the timeout is ``opts.timeout_s``; pass ``firecrawl_max_age``
etc. via ``opts.extra`` to reproduce the rest.
"""

from __future__ import annotations

import base64
import logging
import os
import re
from typing import Any

import httpx

from scrapefold.engines.base import EngineCapabilities, ScrapeEngine
from scrapefold.html_to_text import html_to_both, html_to_text
from scrapefold.options import ScrapeOptions, build_target_headers, strip_extra_prefix
from scrapefold.result import ScrapeResult

logger = logging.getLogger(__name__)

_DEFAULT_OPTS = ScrapeOptions()

# Module-level reference to the SDK class, populated lazily on first use.
# Exposed at module scope so tests can monkeypatch it:
#   patch("scrapefold.engines.firecrawl.AsyncFirecrawlApp", ...)
AsyncFirecrawlApp: Any = None


async def _screenshot_base64(value: str | None, timeout_s: int) -> str | None:
    """Normalize Firecrawl's screenshot payload without changing image bytes (SCRAPEFOLD-75)."""
    if not value:
        return None
    if not isinstance(value, str):
        raise ValueError("Screenshot must be a string")
    value = value.strip()
    if value.lower().startswith(("https://", "http://")):
        async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=True) as client:
            response = await client.get(value)
            response.raise_for_status()
            content = response.content
    else:
        if value.lower().startswith("data:"):
            header, _, value = value.partition(",")
            if not header.lower().startswith("data:image/") or not header.lower().endswith(
                ";base64"
            ):
                raise ValueError("Screenshot must be a base64 image data URI")
        content = base64.b64decode("".join(value.split()), validate=True)
    if not content:
        raise ValueError("Screenshot is empty")
    return base64.b64encode(content).decode("ascii")


def _load_sdk() -> Any:
    """Return the AsyncFirecrawlApp class, importing it on first call.

    Raises ImportError with an installation hint if firecrawl-py is missing.
    """
    global AsyncFirecrawlApp
    if AsyncFirecrawlApp is not None:
        return AsyncFirecrawlApp
    try:
        import firecrawl as _fc  # lazy
    except ImportError as exc:
        raise ImportError(
            "firecrawl-py is required for FirecrawlEngine. "
            "Install it with: pip install scrapefold[firecrawl]"
        ) from exc
    AsyncFirecrawlApp = _fc.AsyncFirecrawlApp
    return AsyncFirecrawlApp


def _adapt(opts: ScrapeOptions) -> dict[str, Any]:
    """Map unified ScrapeOptions to Firecrawl v2 SDK kwargs.

    Returns a dict spread as ``**kwargs`` into ``AsyncFirecrawlApp.scrape()``
    — the v2 SDK reads top-level snake_case kwargs and silently ignores any
    ``params={}`` wrapper.
    """
    kwargs: dict[str, Any] = {}
    headers = build_target_headers(opts)

    if opts.country:
        kwargs["location"] = {"country": opts.country}

    # Firecrawl always renders JS; render_js=False is a best-effort hint
    # that we pass through by limiting formats to markdown.
    if not opts.render_js:
        kwargs["formats"] = ["markdown"]

    # wait_for_selector is routed via a wait-action because the v2 SDK's
    # ``wait_for`` is int-only. wait_ms maps to ``wait_for`` directly.
    if opts.wait_for_selector:
        kwargs["actions"] = [{"type": "wait", "selector": opts.wait_for_selector}]
    elif opts.wait_ms != _DEFAULT_OPTS.wait_ms:
        kwargs["wait_for"] = opts.wait_ms

    # SDK proxy Literal: 'basic' | 'stealth' | 'enhanced' | 'auto'.
    # premium_proxy → "enhanced" (closest semantic match).
    if opts.stealth:
        kwargs["proxy"] = "stealth"
    elif opts.premium_proxy:
        kwargs["proxy"] = "enhanced"

    if headers:
        kwargs["headers"] = headers

    # main_content=True pins onlyMainContent (ai-utils' whole-site crawl sends
    # it, SCRAPEFOLD-26). Otherwise Firecrawl's own default applies.
    if opts.main_content:
        kwargs["only_main_content"] = True

    formats: set[str] = set(kwargs.get("formats", []))
    if not formats:
        if opts.output_format in ("markdown", "auto"):
            formats = {"markdown", "html"}
        elif opts.output_format == "html":
            formats = {"html"}
        elif opts.output_format == "text":
            formats = {"markdown"}
        # "json" is handled separately via /extract; leave formats empty.

    if opts.take_screenshot:
        formats.update({"markdown", "html", "screenshot"} if not formats else {"screenshot"})
    if formats:
        kwargs["formats"] = sorted(formats)

    # Always forward so Firecrawl's internal default cannot win silently when
    # timeout_s matches scrapefold's default. Firecrawl expects milliseconds.
    # A shrinking ladder budget makes timeout_s fractional; the SDK accepts whole numbers only.
    kwargs["timeout"] = int(opts.timeout_s * 1000)

    kwargs.update(strip_extra_prefix(opts.extra, "firecrawl_"))
    return kwargs


class FirecrawlEngine(ScrapeEngine):
    """Firecrawl SaaS engine.

    Calls Firecrawl's ``/scrape`` endpoint for single-URL fetches and
    ``/extract`` when ``output_format="json"`` + ``extra["schema"]`` is set.

    The SDK (firecrawl-py) is lazy-imported so that importing scrapefold
    doesn't require it to be installed.

    ``screenshot_b64`` contains plain base64, normalized from a screenshot URL,
    image data URI or base64 payload. An invalid optional screenshot keeps the
    page content and leaves this field empty. ``raw_html`` fills missing ``html``.
    """

    NAME = "firecrawl"
    REQUIRES_MODULES = ("firecrawl",)
    CAPABILITIES = EngineCapabilities(
        js_rendering=True,
        stealth=True,
        screenshot=True,
        crawl_native=True,
        estimated_cost_usd=0.001,
        billing_unit="call",
        requires_api_key=True,
        proxy_type="datacenter",
        output_native_markdown=True,
        default_timeout_s=60,
        avg_response_mb_estimate=0.5,  # markdown/JSON payload
        bills_failed_attempts=True,
    )
    SUPPORTED_OPTIONS = frozenset(
        {
            "language",
            "country",
            "render_js",
            "wait_ms",
            "wait_for_selector",
            "stealth",
            "premium_proxy",
            "user_agent",
            "custom_headers",
            "cookies",
            "output_format",
            "take_screenshot",
            "main_content",
            "timeout_s",
            "extra",
        }
    )

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key or os.getenv("FIRECRAWL_API_KEY"))

    async def monitor(
        self,
        method: str,
        *parts: str,
        body: dict[str, Any] | None = None,
        limit: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Pass through one v2 monitor response without SDK conversion or pagination."""
        if not self.api_key or not self.api_key.strip():
            raise ValueError("Set FIRECRAWL_API_KEY in the environment or private env file")
        if any(not re.fullmatch(r"[a-zA-Z0-9_-]+", part) for part in parts):
            raise ValueError("Invalid monitor or check ID")
        params = {}
        if limit is not None:
            if not limit.isdecimal() or len(limit) > 3 or not 1 <= int(limit) <= 100:
                raise ValueError("--limit must be 1 to 100")
            params["limit"] = limit
        if status is not None:
            params["status"] = status
        url = "/".join(("https://api.firecrawl.dev/v2/monitor", *parts))
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                params=params,
                json=body,
            )
        try:
            data = response.json()
        except ValueError:
            raise ValueError(
                f"Firecrawl HTTP {response.status_code} returned invalid JSON"
            ) from None
        if not isinstance(data, dict):
            raise ValueError("Invalid Firecrawl monitor response")
        if not response.is_success or data.get("success") is False:
            reason = str(data.get("error") or data.get("message") or "monitor request failed")
            raise ValueError(
                f"Firecrawl HTTP {response.status_code}: {reason.replace(self.api_key, '***')}"
            )
        return data

    # ------------------------------------------------------------------
    # Engine implementation
    # ------------------------------------------------------------------

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        """Call Firecrawl and map the response to ScrapeResult.

        Two branches:
        - Default (/scrape): for all output_format values except json-with-schema.
        - Extract (/extract): when output_format="json" AND extra["schema"] is set.
        """
        # Lazy-import the SDK (raises ImportError if not installed)
        app_cls = _load_sdk()
        app = app_cls(api_key=self.api_key)

        schema: dict[str, Any] | None = opts.extra.get("schema") if opts.extra else None
        use_extract = opts.output_format == "json" and schema is not None

        if use_extract and schema is not None:
            return await self._fetch_extract(app, url, opts, schema)
        return await self._fetch_scrape(app, url, opts)

    async def _fetch_scrape(
        self,
        app: Any,
        url: str,
        opts: ScrapeOptions,
    ) -> ScrapeResult:
        """Call /scrape and map Document → ScrapeResult."""
        sdk_kwargs = _adapt(opts)
        logger.debug("firecrawl /scrape url=%s kwargs=%s", url, sdk_kwargs)

        doc = await app.scrape(url, **sdk_kwargs)

        # --- Text / markdown ---
        markdown = doc.markdown or ""
        html = doc.html or getattr(doc, "raw_html", None) or None

        if markdown and html:
            text, _ = html_to_both(html, base_url=url)
        elif html:
            text, markdown = html_to_both(html, base_url=url)
        else:
            text = html_to_text(markdown) if markdown else ""

        # Ensure text is always populated
        if not text and markdown:
            text = markdown

        # --- Screenshot ---
        try:
            screenshot_b64 = await _screenshot_base64(doc.screenshot, opts.timeout_s)
        except (ValueError, httpx.HTTPError, httpx.InvalidURL) as exc:
            logger.warning(
                "firecrawl screenshot normalization failed (%s); keeping content",
                type(exc).__name__,
            )
            screenshot_b64 = None

        # --- Metadata ---
        meta: dict[str, Any] = {}
        if hasattr(doc, "metadata_dict"):
            meta = doc.metadata_dict or {}
        elif doc.metadata is not None:
            raw = doc.metadata
            if hasattr(raw, "model_dump"):
                meta = raw.model_dump(exclude_none=True)
            elif isinstance(raw, dict):
                meta = raw

        return ScrapeResult(
            url=url,
            text=text,
            markdown=markdown,
            html=html,
            engine=self.NAME,
            elapsed_ms=0,  # base class patches this
            cost_usd=0.001,
            screenshot_b64=screenshot_b64,
            meta=meta,
        )

    async def _fetch_extract(
        self,
        app: Any,
        url: str,
        opts: ScrapeOptions,
        schema: dict[str, Any],
    ) -> ScrapeResult:
        """Call /extract for structured JSON output and map to ScrapeResult."""
        logger.debug("firecrawl /extract url=%s schema=%s", url, schema)

        extract_result = await app.extract(
            urls=[url],
            schema=schema,
        )

        # extract() returns an object with a .data attribute
        json_data = extract_result.data if hasattr(extract_result, "data") else extract_result

        return ScrapeResult(
            url=url,
            text="",
            markdown="",
            html=None,
            engine=self.NAME,
            elapsed_ms=0,  # base class patches this
            cost_usd=0.001,
            json=json_data,
        )


__all__ = ["FirecrawlEngine", "_adapt"]
