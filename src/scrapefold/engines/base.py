"""Base interface for every scrapefold engine.

Each engine subclasses ``ScrapeEngine``, declares its name, capabilities,
and the subset of ``ScrapeOptions`` it actually supports, then implements
the async ``_fetch`` method. The public ``scrape`` entrypoint handles
option-stripping, timing, cost tracking, and uniform error wrapping.

Adding a new engine
-------------------
1. Create ``src/scrapefold/engines/<name>.py`` with a class
   ``class XEngine(ScrapeEngine):``.
2. Set ``NAME``, ``CAPABILITIES``, ``SUPPORTED_OPTIONS``.
3. Implement ``async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult``.
4. Register it in ``engines/__init__.py``.
5. Add tests under ``tests/test_engines/test_<name>.py``.

See ``docs/conventions/golden-rules.md`` and ``CONTRIBUTING.md`` for the
full checklist.
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from importlib.util import find_spec
from typing import ClassVar, Literal
from weakref import WeakValueDictionary

import httpx

from scrapefold._host_utils import same_host
from scrapefold._log_redact import mask_secrets
from scrapefold.html_to_text import page_links
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult

logger = logging.getLogger(__name__)

_deadline: ContextVar[asyncio.Timeout | None] = ContextVar("fetch_deadline", default=None)


@contextmanager
def _pause_deadline() -> Iterator[None]:
    """Suspend this fetch's timer before yielding, even if little time remains."""
    timer = _deadline.get()
    until = timer.when() if timer else None
    if timer is None or until is None:
        yield
        return
    loop = asyncio.get_running_loop()
    started = loop.time()
    timer.reschedule(None)
    try:
        yield
    finally:
        timer.reschedule(until + (loop.time() - started))


async def _queue_wait(wait: Awaitable[None]) -> None:
    with _pause_deadline():
        await wait


# A contended lock retains its loop. Keep it only while parsers are using it.
_parse_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def _parse_slot() -> AsyncIterator[None]:
    lock = _parse_locks.setdefault(id(asyncio.get_running_loop()), asyncio.Lock())
    with _pause_deadline():
        async with lock:
            # Give network callbacks a turn between synchronous page conversions.
            await asyncio.sleep(0.002)
            yield


BillingUnit = Literal["call", "page", "minute", "gb"]
"""Pricing dimension shared by ``EngineCapabilities`` and ladder ``_StepBase``."""

ProxyType = Literal["none", "datacenter", "residential", "mobile"]
ProbeScope = Literal["none", "per_url", "per_domain", "per_session"]


@dataclass(frozen=True)
class EngineCapabilities:
    """Static declaration of what an engine can do.

    Surfaced via the ``list-engines`` CLI and the ``list_engines`` MCP tool
    so the router can pick smartly and humans can compare options at a glance.
    """

    js_rendering: bool = False
    stealth: bool = False
    screenshot: bool = False
    crawl_native: bool = False
    """Has a native crawl endpoint (e.g. Firecrawl ``/crawl``)."""

    # --- Cost model ---
    estimated_cost_usd: float = 0.0
    """Per-call USD estimate (or per-unit cost when ``billing_unit != 'call'``)."""

    billing_unit: BillingUnit = "call"
    """Pricing dimension. ``router.estimate_step_cost`` reads this together
    with ``estimated_cost_usd`` and (for ``"gb"``) the engine's
    ``avg_response_mb_estimate``."""

    avg_response_mb_estimate: float = 2.0
    """Expected response size for ``billing_unit == "gb"``. Browser/unlocker
    engines should override (sessions easily push 10-50 MB)."""

    bills_failed_attempts: bool = False
    """The vendor charges for attempts that don't yield a usable page.

    True for paid per-call vendors: a 200-with-captcha the router later
    rejects as suspicious was still billed vendor-side. Drives race billing —
    ``ladders.derive_budget_accounting`` returns ``"sum_all"`` for any race
    containing a flagged engine (Codex R3-H1). Keep ``False`` for free/local
    engines and self-hosted paid ones with no per-call charge (maxun)."""

    # --- Vendor / geography / policy ---
    requires_api_key: bool = True
    geography: tuple[str, ...] = ()
    """Country codes where this engine's proxies / endpoints are useful.
    Empty tuple = global / no preference."""

    proxy_type: ProxyType = "none"
    legal_constraints: tuple[str, ...] = ()
    """Tags the router cross-checks against ``Policy.legal_constraints_blocked``
    (e.g. ``"consent_required_linkedin"``, ``"no_paid_government"``)."""

    default_timeout_s: int = 60

    # --- Classification ---
    site_classified: bool = False
    """Has site-specific endpoints (LinkedIn, Amazon, Instagram, …)."""

    output_native_markdown: bool = False
    free_tier: bool = True
    deprecated: bool = False
    """Marked for removal; not in the auto-selection chain."""


class ScrapeEngine(ABC):
    """Abstract base for every scrape engine."""

    NAME: ClassVar[str] = ""
    REQUIRES_MODULES: ClassVar[tuple[str, ...]] = ()
    CAPABILITIES: ClassVar[EngineCapabilities] = EngineCapabilities()
    SUPPORTED_OPTIONS: ClassVar[frozenset[str]] = frozenset()
    """Names of ``ScrapeOptions`` fields the engine honors. Other fields
    are stripped (with a DEBUG log) before ``_fetch`` is called."""

    PROBE_SCOPE: ClassVar[ProbeScope] = "none"
    """How often ``probe()`` must succeed before the engine is considered usable.

    - ``none``: no probe (default).
    - ``per_url``: probe each URL — only when viability genuinely varies per URL.
    - ``per_domain``: probe once per registered domain (e.g. ``reddit.com``)
      for the session. Subdomains share the cache key.
    - ``per_session``: probe once per process lifetime.

    The router (S7) maintains the cache; engines just declare scope and
    implement ``probe()``.
    """

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key

    async def probe(self, url: str) -> bool:
        """Cheap viability check. Default: always usable.

        Engines whose backend API can disappear (Reddit's ``/.json``, vendor
        deprecations) override this with a HEAD or low-cost call. The router
        caches the result per ``PROBE_SCOPE``.
        """
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    async def scrape(self, url: str, opts: ScrapeOptions | None = None) -> ScrapeResult:
        """Public entry. Handles option-stripping + timing + error wrapping."""
        opts = opts or ScrapeOptions()
        if opts.polite and self.NAME != "requests":
            raise EngineError(self.NAME, "polite mode requires the requests engine")
        stripped = self._strip_unsupported(opts)
        loop = asyncio.get_running_loop()
        timer = asyncio.timeout(opts.timeout_s)
        try:
            async with timer:
                token = _deadline.set(timer)
                try:
                    result = await self._fetch(url, stripped)
                finally:
                    _deadline.reset(token)
                    # Queue waits shift the deadline, so exclude them from walk spend too.
                    until = timer.when()
                    assert until is not None
                    elapsed = int((loop.time() - until + opts.timeout_s) * 1000)
        except TimeoutError as exc:
            raise EngineError(
                self.NAME, f"timeout after {opts.timeout_s:g}s", elapsed, exc
            ) from exc
        except PoliteWaitTooLong:
            # A scheduling refusal is not a timed engine failure.
            raise
        except EngineError as exc:
            # Re-raise structured errors from _fetch without double-wrapping.
            # Patch elapsed_ms if the engine left it at 0.
            logger.warning("%s failed for %s: %s", self.NAME, url, exc)
            if exc.elapsed_ms == 0:
                raise replace(exc, elapsed_ms=elapsed) from exc.__cause__
            raise
        except Exception as exc:
            logger.warning("%s failed for %s: %s", self.NAME, url, mask_secrets(str(exc)))
            if isinstance(exc, httpx.HTTPStatusError):
                raise EngineError.from_response(self.NAME, exc.response, str(exc), elapsed) from exc
            raise EngineError(self.NAME, str(exc), elapsed) from exc
        # Patch elapsed_ms in case the engine didn't set it
        if result.elapsed_ms == 0:
            result = replace(result, elapsed_ms=elapsed)
        # Link metadata uses the original options, independently of vendor support.
        links = (
            page_links(result.html, result.markdown, base_url=result.url)
            if opts.include_links
            else []
        )
        if not opts.include_external_links:
            links = [link for link in links if same_host(link, result.url, opts.follow_subdomains)]
        result = replace(result, links=links)
        # Optional main-content extraction is engine-agnostic: it runs on the
        # HTML any engine returned, so it lives here rather than in each _fetch.
        # Keyed off the ORIGINAL opts because main_content is not in any
        # engine's SUPPORTED_OPTIONS and would be stripped before _fetch.
        if opts.main_content and result.html:
            result = self._apply_main_content(result)
        return result

    @staticmethod
    def _apply_main_content(result: ScrapeResult) -> ScrapeResult:
        """Re-derive text/markdown from the main article body when possible.

        No-op (returns ``result`` unchanged) when trafilatura is unavailable or
        finds no extractable content — so enabling ``main_content`` can never
        blank an otherwise-good result.
        """
        from scrapefold.html_to_text import html_to_main_content

        extracted = html_to_main_content(result.html or "", base_url=result.url)
        if extracted is None:
            return result
        text, markdown = extracted
        return replace(result, text=text, markdown=markdown)

    # ------------------------------------------------------------------
    # Subclass hooks
    # ------------------------------------------------------------------
    @abstractmethod
    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        """Engine-specific fetch. Receives only supported options."""

    def is_installed(self) -> bool:
        """Check optional top-level packages without importing their SDKs."""
        return all(find_spec(name) is not None for name in self.REQUIRES_MODULES)

    def is_available(self) -> bool:
        """Whether this engine can run right now (vendor SDK installed, key present)."""
        return self.is_installed() and (
            not self.CAPABILITIES.requires_api_key or bool(self.api_key)
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _strip_unsupported(self, opts: ScrapeOptions) -> ScrapeOptions:
        """Return a copy of ``opts`` with unsupported fields reset to defaults.

        Unsupported fields are logged at DEBUG level so behavior is debuggable
        without spamming production logs.
        """
        if not self.SUPPORTED_OPTIONS:
            return opts
        defaults = ScrapeOptions()
        changes: dict[str, object] = {}
        for fname in opts.__dataclass_fields__:
            if fname in self.SUPPORTED_OPTIONS:
                continue
            current = getattr(opts, fname)
            default = getattr(defaults, fname)
            if current != default:
                logger.debug(
                    "engine=%s dropping unsupported opt=%s value=%r",
                    self.NAME,
                    fname,
                    current,
                )
                changes[fname] = default
        return opts.with_updates(**changes) if changes else opts


@dataclass(frozen=True)
class EngineError(Exception):
    """Raised when an engine fails. Wraps the original exception."""

    engine: str
    message: str
    elapsed_ms: int = 0
    cause: BaseException | None = field(default=None, compare=False, repr=False)

    status_code: int | None = field(default=None, kw_only=True)
    retry_after_s: float | None = field(default=None, kw_only=True)

    @classmethod
    def from_response(
        cls, engine: str, response: httpx.Response, message: str, elapsed_ms: int = 0
    ) -> EngineError:
        from scrapefold.crawler.throttle import retry_after

        header = response.headers.get("retry-after", "")
        delay = retry_after(response.status_code, header)
        return cls(
            engine,
            message,
            elapsed_ms,
            status_code=response.status_code,
            retry_after_s=delay if delay or header.strip() == "0" else None,
        )

    def __post_init__(self) -> None:
        # httpx errors quote the request URL, which carries ?apiKey=... for
        # query-param vendors (Twingly, Scrapingdog); never let it reach output.
        object.__setattr__(self, "message", mask_secrets(self.message))

    def __str__(self) -> str:
        return f"[{self.engine}] {self.message}"


class PoliteWaitTooLong(EngineError):  # noqa: N818
    """A polite fetch would wait too long. retry_at is a Unix timestamp."""

    def __init__(self, wait_s: float, retry_at: float) -> None:
        super().__init__("requests", f"polite wait of {wait_s:.3f}s exceeds the configured limit")
        self.wait_s = wait_s
        self.retry_at = retry_at

    def __reduce__(self) -> tuple[type[PoliteWaitTooLong], tuple[float, float]]:
        return type(self), (self.wait_s, self.retry_at)


@dataclass(frozen=True)
class RobotsUnavailable(EngineError):  # noqa: N818
    """A robots check failed before the router could authorize any reader."""

    robots_status: int | None = None


class RobotsDisallowed(EngineError):  # noqa: N818
    """robots.txt forbids the requested URL. No page request was sent."""


@dataclass(frozen=True)
class RedirectScopeViolation(EngineError):  # noqa: N818 — intentional domain-specific name
    """Raised when a redirect leaves the declared same-host scope.

    Subclass of :class:`EngineError` so all existing ``isinstance(exc,
    EngineError)`` checks still match.  The router catches this specific
    subclass *before* the generic ``EngineError`` handler and terminates the
    walk immediately — no escalation to other engines.

    ``target`` is the off-host URL that triggered the violation.
    """

    target: str = ""


__all__ = [
    "BillingUnit",
    "EngineCapabilities",
    "EngineError",
    "PoliteWaitTooLong",
    "ProbeScope",
    "ProxyType",
    "RedirectScopeViolation",
    "RobotsDisallowed",
    "ScrapeEngine",
]
