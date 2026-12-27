"""Host-comparison utilities shared by the crawler and the requests engine.

Kept in a top-level private module to avoid a circular dependency between
``scrapefold.crawler.sitemap`` (which needs host checking) and
``scrapefold.engines.requests`` (which also needs host checking for redirect
scope enforcement).
"""

from __future__ import annotations

from urllib.parse import ParseResult, urlparse

import httpx
import tldextract


def _is_invalid_location_error(exc: httpx.RemoteProtocolError) -> bool:
    """Return True if a RemoteProtocolError came from a malformed Location header.

    httpx's message for this case is stable across versions tested:
    'Invalid URL in location header: ...'. Any other RemoteProtocolError
    (server disconnects, malformed response bodies) returns False.
    """
    return "Invalid URL in location header" in str(exc)


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _custom_port(parsed: ParseResult) -> int | None:
    port = parsed.port
    return None if port == _DEFAULT_PORTS[parsed.scheme] else port


def same_hostname(host: str, other: str) -> bool:
    """Compare parsed hostnames, ignoring a single leading www label."""
    return host.removeprefix("www.") == other.removeprefix("www.")


def same_host(url: str, root: str, follow_subdomains: bool) -> bool:
    """Return True if *url* is on the same host as *root*.

    When *follow_subdomains* is ``False`` (the default), only an exact
    host match (www/apex-normalised) passes.  When ``True``, all subdomains
    of the same registered domain pass. In both cases non-default ports must match.

    Returns ``False`` for non-HTTP/HTTPS URLs and for unparseable inputs.
    """
    try:
        url_parsed = urlparse(url)
        root_parsed = urlparse(root)
        url_host, root_host = url_parsed.hostname, root_parsed.hostname
        if not url_host or not root_host:
            return False
        if _custom_port(url_parsed) != _custom_port(root_parsed):
            return False
    except (KeyError, ValueError):
        return False

    if follow_subdomains:

        def _reg_domain(u: str) -> str:
            ext = tldextract.extract(u)
            return f"{ext.domain}.{ext.suffix}" if ext.suffix else ext.domain

        return _reg_domain(url) == _reg_domain(root)
    return same_hostname(url_host, root_host)


__all__ = ["_is_invalid_location_error", "same_host", "same_hostname"]
