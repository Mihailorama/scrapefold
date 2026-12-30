"""ImpersonateEngine — plain HTTP with Safari's TLS fingerprint, then link-preview fallbacks.

No browser, no API key. The request goes out with curl_cffi's Safari TLS/HTTP2 fingerprint.
If the answer looks like a block page, it is fetched again as the link-preview bots of Slack
and Facebook/iMessage, which many sites serve so that shared links unfurl. Approach taken from
Belluxx/sharp-search (MIT). On the 41 pages of the anti-bot bench that the free ladder failed
on 2026-12-08, these two tricks rescued 16 (SCRAPEFOLD-17, scripts/bench_antibot.py).

``opts.extra["impersonate_fallbacks"] = False`` skips the link-preview retries.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urljoin

from scrapefold._host_utils import same_host as _same_host
from scrapefold.detection import is_suspicious
from scrapefold.engines.base import (
    EngineCapabilities,
    RedirectScopeViolation,
    _parse_slot,
)
from scrapefold.html_to_text import html_to_both
from scrapefold.options import ScrapeOptions, build_target_headers
from scrapefold.pool import _HttpEngine
from scrapefold.result import ScrapeResult

logger = logging.getLogger(__name__)

# None = keep the User-Agent that matches the Safari fingerprint.
_ATTEMPTS: tuple[tuple[str, str | None], ...] = (
    ("safari", None),
    ("slackbot", "Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)"),
    (
        "link_preview",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_11_1) AppleWebKit/601.2.4 (KHTML, like Gecko) "
        "Version/9.0.1 Safari/601.2.4 facebookexternalhit/1.1 Facebot Twitterbot/1.0",
    ),
)
_BLOCK_STATUS = frozenset({401, 403, 429, 503})
_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})
_MAX_HOPS = 5


def _session_class() -> Any:
    from curl_cffi.requests import AsyncSession

    return AsyncSession


class ImpersonateEngine(_HttpEngine):
    """Safari-fingerprinted HTTP GET with link-preview User-Agent fallbacks."""

    NAME = "impersonate"
    REQUIRES_MODULES = ("curl_cffi",)
    CAPABILITIES = EngineCapabilities(
        js_rendering=False,
        stealth=True,
        screenshot=False,
        requires_api_key=False,
        estimated_cost_usd=0.0,
        billing_unit="call",
        proxy_type="none",
        free_tier=True,
        default_timeout_s=20,
    )
    SUPPORTED_OPTIONS = frozenset(
        {"language", "country", "custom_headers", "cookies", "proxy", "timeout_s", "extra"}
    )

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        extra = opts.extra or {}
        attempts = _ATTEMPTS if extra.get("impersonate_fallbacks", True) else _ATTEMPTS[:1]
        scope = extra.get("same_host_redirect_scope")
        base_headers = build_target_headers(opts, include_cookies=False)
        base_headers.pop("User-Agent", None)  # a foreign UA would contradict the TLS fingerprint

        result: ScrapeResult | None = None
        # curl_cffi sets its total timeout to the sum of the pair.
        connect = extra.get("_connect_timeout_s", opts.timeout_s)
        async with self._client(
            url,
            _session_class(),
            impersonate="safari",
            timeout=(connect, opts.timeout_s - connect)
            if connect < opts.timeout_s
            else float(opts.timeout_s),
            cookies=opts.cookies or {},
            proxy=opts.proxy,
        ) as session:
            for label, user_agent in attempts:
                headers = dict(base_headers)
                if user_agent:
                    headers["User-Agent"] = user_agent
                response = await self._get(session, url, headers, scope)
                async with _parse_slot():
                    result = self._to_result(response, label)
                    if response.status_code not in _BLOCK_STATUS and not is_suspicious(result):
                        return result
                logger.debug("impersonate: %s looked blocked for %s", label, url)
        assert result is not None
        return result  # the last attempt; the router's detection decides on escalation

    async def _get(self, session: Any, url: str, headers: dict[str, str], scope: Any) -> Any:
        if scope is None:
            return await session.get(url, headers=headers, allow_redirects=True)
        # Same SSRF guard as the requests engine: never fetch an off-host redirect target.
        current = url
        for _ in range(_MAX_HOPS):
            response = await session.get(current, headers=headers, allow_redirects=False)
            location = response.headers.get("location")
            if response.status_code not in _REDIRECT_STATUS or not location:
                return response
            target = urljoin(current, location)
            if not _same_host(target, scope["root"], scope.get("follow_subdomains", False)):
                raise RedirectScopeViolation(
                    engine=self.NAME,
                    message=f"redirect to off-host target rejected (root={scope['root']!r} target={target!r})",
                    elapsed_ms=0,
                    target=target,
                )
            current = target
        return response

    def _to_result(self, response: Any, label: str) -> ScrapeResult:
        content_type = response.headers.get("content-type", "")
        body = response.text
        is_html = "html" in content_type.lower() or "<html" in body[:512].lower()
        if is_html:
            text, markdown = html_to_both(body, base_url=str(response.url))
        else:
            text = markdown = body
        return ScrapeResult(
            url=str(response.url),
            text=text,
            markdown=markdown,
            html=body if is_html else None,
            engine=self.NAME,
            elapsed_ms=0,
            meta={
                "status_code": response.status_code,
                "content_type": content_type,
                "final_url": str(response.url),
                "impersonate_attempt": label,
                "headers": dict(response.headers),
                "cookies": dict(response.cookies),
            },
        )


__all__ = ["ImpersonateEngine"]
