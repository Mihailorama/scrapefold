"""crawler — sitemap discovery + filtering + stitching.

Public entry point: ``async def crawl(root, opts, output) -> CrawlResult``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from urllib.parse import urljoin

import httpx

import scrapefold.crawler.sitemap as sitemap
from scrapefold._host_utils import _is_invalid_location_error
from scrapefold._host_utils import same_host as _same_host
from scrapefold.cache import Cache, make_key
from scrapefold.crawler.boilerplate import strip_repeated_blocks
from scrapefold.crawler.result import CrawlResult
from scrapefold.crawler.stitcher import write_stitched
from scrapefold.crawler.throttle import AutoThrottle, host_of
from scrapefold.options import ScrapeOptions
from scrapefold.pool import EnginePool
from scrapefold.result import ScrapeResult

logger = logging.getLogger(__name__)

_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})


def _default_output_path() -> Path:
    """Allocate a unique temp file for crawl output.

    Callers should pass an explicit ``output=`` parameter for predictable paths.
    Using mkstemp avoids both concurrent-crawl clobbering and symlink-race
    attacks on shared temp directories.
    """
    fd, path = tempfile.mkstemp(prefix="scrapefold-crawl-", suffix=".md")
    os.close(fd)  # mkstemp returns an open fd; we just want the path
    return Path(path)


def _make_engine_aware_fetcher(
    crawl_opts: ScrapeOptions, pool: EnginePool, discovered: dict[str, ScrapeResult], max_pages: int
) -> sitemap.DiscoveryFetcher:
    """Build a :class:`~scrapefold.crawler.sitemap.DiscoveryFetcher` that
    routes sitemap / robots / BFS fetches through the full scrapefold engine
    ladder (TECH_DEBT #10).

    On a Cloudflare-protected site the cheap ``requests`` engine returns a
    403 block page for ``/sitemap.xml`` — the router detects it via
    ``is_suspicious`` and escalates to ``scrapling_stealth``, which returns
    the real sitemap XML.  Without this hook the discovery walk uses a raw
    ``httpx.AsyncClient`` and collapses to ``{root}`` on protected sites.

    Returns ``None`` when scrape raises :class:`AllEnginesFailed` — discovery
    treats that as a missing-resource signal and falls through to the next
    tier (robots.txt / BFS).
    """
    from scrapefold import scrape  # local import to avoid module-load cycle

    async def fetch(url: str) -> sitemap.FetchedDoc | None:
        try:
            result = await scrape(url, crawl_opts, pool=pool)
        except Exception as exc:
            logger.debug(
                "crawler: discovery fetch via engine ladder failed url=%s err=%s",
                url,
                exc,
            )
            return None

        status_code = int(result.meta.get("status_code", 200))
        # SCRAPEFOLD-6: only requests checks redirect scope on every GET hop.
        # Key by the requested URL so a cleaned URL still gets its own fetch.
        if (
            result.engine == "requests"
            and status_code == 200
            and result.html is not None
            and not crawl_opts.polite
            and not crawl_opts.autothrottle
            and len(discovered) < max_pages
        ):
            discovered[url] = result

        # Prefer raw HTML/XML when the engine preserved it (BFS link
        # extraction and sitemap XML parsing both need the original body).
        # Fall back to text — for the requests engine that IS the raw body;
        # for markdown-only engines (jina) it's degraded but still usable
        # for robots.txt directives.
        body = result.html if result.html is not None else result.text
        headers_raw = result.meta.get("headers") or {}
        if not isinstance(headers_raw, dict):
            headers_raw = {}
        return sitemap.FetchedDoc(
            status_code=status_code,
            text=body or "",
            headers={str(k).lower(): str(v) for k, v in headers_raw.items()},
        )

    return fetch


async def _preflight_head(
    client: httpx.AsyncClient,
    url: str,
    root: str,
    follow_subdomains: bool,
) -> bool:
    """HEAD *url* without following redirects; return True if safe to scrape.

    Returns False (skip the URL) when the server issues a 3xx redirect to an
    off-host target.  Returns True for 2xx, 4xx, 5xx, and same-host redirects.

    NOTE: HEAD and GET can return different status codes on some servers
    (e.g. a HEAD 405 does not mean GET will fail).  This check is conservative:
    it only blocks off-host redirects; it never blocks non-redirect responses.
    """
    try:
        resp = await client.head(url, follow_redirects=False)
    except httpx.RemoteProtocolError as exc:
        # httpx parses the Location header even on follow_redirects=False;
        # a malformed Location (e.g. unterminated IPv6 bracket) raises
        # RemoteProtocolError BEFORE we can inspect the response.
        if _is_invalid_location_error(exc):
            logger.debug(
                "crawler: preflight HEAD raised malformed-Location error for %s — skipping url: %s",
                url,
                exc,
            )
            return False  # URL is unsafe to crawl — malformed redirect Location
        logger.debug("crawler: preflight HEAD transient protocol error url=%s err=%s", url, exc)
        return True  # transient protocol failure — let the engine layer try
    except httpx.HTTPError as exc:
        logger.debug("crawler: preflight HEAD failed url=%s err=%s", url, exc)
        # Cannot confirm safety; let the scrape engine decide
        return True

    if resp.status_code not in _REDIRECT_STATUS:
        return True  # 2xx / 4xx / 5xx — proceed to scrape

    location = resp.headers.get("location")
    if not location:
        return True  # malformed redirect — let scrape engine handle it

    try:
        target = urljoin(url, location)
    except ValueError:
        logger.debug(
            "crawler: malformed Location header %r in preflight for %s — skipping url",
            location,
            url,
        )
        return False
    if _same_host(target, root, follow_subdomains):
        return True  # same-host redirect — safe

    logger.warning("crawler: skipping url=%s — redirects off-host to %s", url, target)
    return False


def _build_throttle(opts: ScrapeOptions) -> AutoThrottle | None:
    """Construct an :class:`AutoThrottle` when ``opts.autothrottle`` is set.

    Tuning knobs are read from ``opts.extra["autothrottle_*"]`` so the crawl
    stays configurable without widening the top-level schema for a niche knob.
    Returns ``None`` when adaptive throttling is disabled.
    """
    if not opts.autothrottle:
        return None

    def _num(key: str, default: float) -> float:
        raw = opts.extra.get(f"autothrottle_{key}")
        try:
            return float(raw) if raw is not None else default
        except (TypeError, ValueError):
            logger.debug("crawler: bad autothrottle_%s=%r — using default %s", key, raw, default)
            return default

    return AutoThrottle(
        target_concurrency=_num("target_concurrency", 1.0),
        start_delay=_num("start_delay", 1.0),
        max_delay=_num("max_delay", 60.0),
        min_delay=_num("min_delay", 0.0),
    )


def _strip_boilerplate(results: list[ScrapeResult]) -> list[ScrapeResult]:
    """Drop site chrome repeated across pages from each page's markdown and text."""
    from dataclasses import replace as _replace

    markdown = strip_repeated_blocks([r.markdown for r in results])
    text = strip_repeated_blocks([r.text for r in results])
    return [
        _replace(r, markdown=md, text=tx) for r, md, tx in zip(results, markdown, text, strict=True)
    ]


async def crawl(
    root: str,
    opts: ScrapeOptions | None = None,
    output: Path | str | None = None,
    *,
    concurrency: int = 4,
) -> CrawlResult:
    """Walk a site → produce one stitched markdown file.

    Discovery: sitemap → robots → BFS (see ``crawler.sitemap``).
    Per-URL fetch delegates to ``scrapefold.scrape`` after a lightweight
    HEAD pre-flight that rejects scrape-time off-host redirects (SSRF guard).
    Output: ``crawler.stitcher.write_stitched``.

    Pass an explicit ``output=`` for a predictable output path; omitting it
    allocates a unique temp file via :func:`_default_output_path`.

    Returns a :class:`~scrapefold.crawler.result.CrawlResult` with the
    per-URL pages, the stitched markdown path, and per-URL failure strings.

    **SSRF protection**

    ``crawl`` injects ``opts.extra["same_host_redirect_scope"]`` into the
    per-URL options so the ``requests`` engine raises
    :class:`~scrapefold.engines.base.RedirectScopeViolation` on any off-host
    redirect.  The router catches this exception and *terminates the walk* for
    that URL — it does **not** escalate to other engines, which would simply
    follow the redirect on their own backend.

    **Scope-aware**: ``requests`` engine only.

    **NOT scope-aware**: vendor engines (firecrawl, scrapingbee, cloudflare,
    jina, brightdata) and local stealth engines (scrapling, crawl4ai,
    cloakbrowser, selenium).  If invoked directly via
    ``opts.engines=("firecrawl",)`` or reached via the default escalation
    ladder, they may follow off-host redirects on their backend without raising.
    For SSRF-sensitive deployments embedded in services, restrict engine
    selection with ``opts.engines=("requests",)`` in ``crawl_site`` calls, or
    add network-layer egress controls.

    **Cache integration**

    If ``opts.extra["cache_dir"]`` is set, a :class:`~scrapefold.cache.Cache`
    is consulted before each per-URL scrape and populated after each success.
    ``opts.skip_cache=True`` bypasses both read and write.
    """
    from dataclasses import replace as _replace

    from scrapefold import scrape  # local import — avoids circular

    opts = opts or ScrapeOptions()
    if concurrency < 1:
        raise ValueError("Concurrency limits must be positive")
    if opts.polite or opts.autothrottle:
        concurrency = 1
    max_pages = opts.max_pages if opts.max_pages is not None else 100
    if max_pages <= 0:
        if output is None:
            output = _default_output_path()
        output_path = Path(output)
        write_stitched([], output_path)
        return CrawlResult(pages=(), stitched_path=output_path, failures=())

    # Build a derived options object that carries the redirect-scope guard.
    # We do NOT mutate the caller's opts — use dataclasses.replace to fork.
    # Constructed before discover_urls so the engine-aware fetcher uses it.
    crawl_extra = {
        **opts.extra,
        "same_host_redirect_scope": {
            "root": root,
            "follow_subdomains": opts.follow_subdomains,
        },
    }
    crawl_opts = _replace(opts, extra=crawl_extra)

    cache: Cache | None = None
    cache_dir_raw = opts.extra.get("cache_dir")
    if cache_dir_raw is not None:
        ttl_days = int(opts.extra.get("cache_ttl_days", 7))
        cache = Cache(dir=Path(str(cache_dir_raw)), ttl_days=ttl_days)

    pool = EnginePool(_reuse_http=True)
    results: list[ScrapeResult] = []
    failures: list[str] = []
    follow_subdomains = opts.follow_subdomains
    throttle = None if opts.polite else _build_throttle(opts)

    discovered: dict[str, ScrapeResult] = {}
    discovery_fetcher = _make_engine_aware_fetcher(crawl_opts, pool, discovered, max_pages)

    try:
        urls = await sitemap.discover_urls(
            root,
            max_urls=max_pages,
            max_depth=opts.max_depth,
            follow_subdomains=opts.follow_subdomains,
            fetcher=discovery_fetcher,
            concurrency=concurrency,
        )
        logger.info("crawler: discovered %d urls from %s", len(urls), root)

        if not urls:
            urls = [root]  # at least try the root

        async with httpx.AsyncClient(timeout=10.0) as head_client:

            async def fetch(url: str) -> ScrapeResult | None:
                # Polite GETs check every hop. An unguarded HEAD would bypass robots.
                if not opts.polite and not await _preflight_head(
                    head_client, url, root, follow_subdomains
                ):
                    logger.info("crawler: url skipped (redirect_offhost) url=%s", url)
                    return None

                cache_key = make_key(url, crawl_opts) if cache is not None else None
                if cache is not None and cache_key is not None:
                    cached = await cache.get(cache_key, opts=opts)
                    if cached is not None:
                        logger.debug("crawler: cache hit url=%s", url)
                        return cached

                if throttle is not None:
                    delay = throttle.delay_for(host_of(url))
                    if delay > 0:
                        await asyncio.sleep(delay)

                result = discovered.pop(url, None) or await scrape(url, crawl_opts, pool=pool)
                if throttle is not None:
                    throttle.record(
                        host_of(url),
                        latency_s=result.elapsed_ms / 1000.0,
                        status_code=result.status_code,
                    )

                if cache is not None and cache_key is not None:
                    await cache.set(cache_key, result, opts=opts)
                return result

            # Workers take the next URL without an intervening await. Only the
            # indexed outcomes, never the number of tasks, grow with the site.
            pending = enumerate(urls)
            outcomes: list[ScrapeResult | str | None] = [None] * len(urls)

            async def worker() -> None:
                for index, url in pending:
                    try:
                        outcomes[index] = await fetch(url)
                    except Exception as exc:
                        logger.warning("crawler: scrape failed url=%s err=%s", url, exc)
                        outcomes[index] = f"{url}:{type(exc).__name__}:{exc}"
                        if throttle is not None:
                            throttle.record(
                                host_of(url), latency_s=None, status_code=None, failed=True
                            )

            async with asyncio.TaskGroup() as group:
                for _ in range(min(concurrency, len(urls))):
                    group.create_task(worker())

            for outcome in outcomes:
                if isinstance(outcome, str):
                    failures.append(outcome)
                elif outcome is not None:
                    results.append(outcome)
    finally:
        await pool.aclose()

    if opts.strip_boilerplate and len(results) > 1:
        results = _strip_boilerplate(results)

    if output is None:
        output = _default_output_path()
    output_path = Path(output)

    write_stitched(results, output_path)
    return CrawlResult(
        pages=tuple(results),
        stitched_path=output_path,
        failures=tuple(failures),
    )


__all__ = ["crawl"]
