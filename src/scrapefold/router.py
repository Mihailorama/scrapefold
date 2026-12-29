"""Walk a per-site-class ladder and return the first good result.

Pure orchestration — engines come from ``scrapefold.engines.get_engine``, the
ladder from ``scrapefold.ladders.get_ladder``. The router does no I/O itself;
policy and cost are enforced uniformly via ``_attempt_engine`` for every
engine regardless of whether it arrives via the default ladder or
``opts.engines`` override.

Only free, first-good-wins steps can overlap. A billable request can cost
money even when cancelled or rejected, so paid and mixed steps still stop
at the first good result in declaration order. Each attempted charge counts.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import ssl
from contextlib import nullcontext
from dataclasses import dataclass, field, replace

import httpx
import tldextract

from scrapefold.detection import is_script_shell, is_suspicious, reclassify_from_response
from scrapefold.engines import get_engine
from scrapefold.engines.base import (
    EngineError,
    PoliteWaitTooLong,
    RedirectScopeViolation,
    RobotsDisallowed,
    RobotsUnavailable,
    ScrapeEngine,
)
from scrapefold.envfile import ensure_env_loaded, extra_engines
from scrapefold.ladders import (
    _COPIES,
    _GENERAL_LADDER,
    FREE_BROWSERS,
    AllEnginesFailed,
    BudgetMode,
    Policy,
    RaceStep,
    SequentialStep,
    SiteClass,
    WalkBudget,
    classify_url,
    estimate_step_cost,
    flatten_ladder,
    general_steps,
    get_default_policy,
    get_ladder,
    step_engines,
    with_extra_browsers,
)
from scrapefold.options import ScrapeOptions
from scrapefold.pool import EnginePool, _BatchPool
from scrapefold.proxy import SessionPool, build_pool_from_options
from scrapefold.result import ScrapeAttempt, ScrapeResult

logger = logging.getLogger(__name__)

_DEFAULT_MAX_ENGINES = 24
_LOCAL = frozenset(
    {
        "requests",
        "impersonate",
        *FREE_BROWSERS,
        "scrapling_fast",
        "pixelrag",
        "telegram",
        "linkedin_public",
    }
)
_HTTP = {"requests", "impersonate"}
_DEFAULT_MAX_COST_USD = 0.05
_DEFAULT_AVG_RESPONSE_MB = 2.0
_DEFAULT_PROXY_ROTATIONS = 2
"""Extra same-engine retries behind a fresh exit IP before escalating a tier."""


def _resolve_session_pool(opts: ScrapeOptions) -> SessionPool | None:
    """Return the proxy rotation pool for this walk, or ``None`` when unset.

    A pre-built ``extra["proxy_pool"]`` (caller-owned, may span a whole crawl)
    wins over ``opts.proxies`` (a static list turned into a per-walk pool).
    """
    prebuilt = opts.extra.get("proxy_pool")
    if isinstance(prebuilt, SessionPool):
        return prebuilt
    return build_pool_from_options(opts.proxies)


# ---------------------------------------------------------------------------
# Probe cache (P1 #7)
# ---------------------------------------------------------------------------

_PROBE_CACHE: dict[tuple[str, str], bool] = {}


def _probe_scope_key(engine_cls: type[ScrapeEngine], url: str) -> tuple[str, str] | None:
    """Return the ``(engine_name, scope_key)`` cache key, or ``None`` if scope=='none'."""
    scope = getattr(engine_cls, "PROBE_SCOPE", "none")
    if scope == "none":
        return None
    if scope == "per_url":
        return (engine_cls.NAME, url)
    if scope == "per_domain":
        ext = tldextract.extract(url)
        domain = f"{ext.domain}.{ext.suffix}" if ext.suffix else ext.domain
        return (engine_cls.NAME, domain)
    if scope == "per_session":
        return (engine_cls.NAME, "_session")
    return None


def _resolve_policy(opts: ScrapeOptions, site_class: SiteClass) -> Policy:
    override = opts.extra.get("policy")
    if isinstance(override, Policy):
        return override
    return get_default_policy(site_class)


def _apply_budget_mode(budget: WalkBudget, mode: BudgetMode) -> None:
    """Mutate *budget* per the step's declared ``budget_mode`` (P1 #1).

    - ``inherit`` (default): no-op — the step spends from the running budget.
    - ``reset_user_fast_track``: zero ``cost_usd`` / ``engines_tried`` so a
      user-blessed expensive tier gets fresh cost + engine-count headroom, but
      keep ``elapsed_ms`` and ``reclassifications`` — a fast track must not
      restart the clock or re-arm the reclassification loop guard.
    - ``reset_fresh_session``: zero the spend clocks too (``elapsed_ms``,
      ``cost_usd``, ``engines_tried``, ``reclassifications``).
      ``visited_site_classes`` is deliberately preserved in both modes: it is
      loop-guard state, not budget — clearing it could re-enable A→B→A
      reclassification ping-pong.
    """
    if mode == "inherit":
        return
    budget.cost_usd = 0.0
    budget.engines_tried.clear()
    if mode == "reset_fresh_session":
        budget.elapsed_ms = 0
        budget.reclassifications = 0
    logger.debug("router: budget_mode=%s applied — budget counters reset", mode)


# ---------------------------------------------------------------------------
# Return value from _attempt_engine
# ---------------------------------------------------------------------------


@dataclass
class _AttemptResult:
    """Return value from ``_attempt_engine``.

    Decouples the three possible outcomes cleanly:
    - ``result`` is set → winner found (keep_walking is False).
    - ``result`` is None, ``keep_walking`` is True  → skip/fail, try next.
    - ``result`` is None, ``keep_walking`` is False → budget exhausted, stop.

    ``cost_delta`` and ``elapsed_delta`` are always >= 0 and must be applied
    by the caller to its running budget counters.
    """

    result: ScrapeResult | None
    keep_walking: bool
    cost_delta: float = 0.0
    elapsed_delta: float = 0.0
    connect_timeout: bool = False
    blocked: ScrapeResult | None = None
    """Last empty/suspicious result, kept for response-signature reclassification."""


@dataclass
class _Route:
    url: str
    pool: EnginePool
    dns_retried: bool = False
    connection_failures: set[str] = field(default_factory=set)
    missing: bool = False
    browser_tried: bool = False
    category: str = "other"
    reason: str = "unknown"
    copies_only: bool = False
    http_statuses: dict[str, int | None] = field(default_factory=dict)

    def record(
        self,
        name: str,
        status: int | None,
        exc: EngineError | None = None,
        page: ScrapeResult | None = None,
    ) -> None:
        failure = _network_failure(exc) if exc else None
        cause = exc.cause or exc.__cause__ if exc else None
        message = exc.message.lower() if exc else ""
        if (
            name not in _LOCAL
            and name not in (*_COPIES, "wayback")
            and self.connection_failures == _HTTP
            and failure == "connect"
        ):
            self.copies_only = True
        if name in _HTTP:
            self.http_statuses[name] = status
            statuses = set(self.http_statuses.values())
            if 404 in statuses and statuses.intersection((401, 403, 429)):
                self.missing = False
                self.category = self.reason = "blocked"
                return
        if name in _LOCAL and status in (404, 410):
            self.missing = True
        if name not in _HTTP and (self.http_statuses or self.reason != "unknown"):
            return
        if status in (404, 410):
            self.reason = "not_found"
        elif status == 202:
            self.category, self.reason = "robot_check", "blocked"
        elif status in (401, 403, 429):
            self.category, self.reason = "blocked", "blocked"
        elif status and status >= 500:
            self.category, self.reason = "slow_or_server_error", "server_error"
        elif failure == "dns":
            self.reason = "dns"
        elif failure == "certificate":
            self.category, self.reason = "certificate", "tls"
        elif failure == "connect":
            self.category = "no_connection"
            if isinstance(cause, ConnectionResetError) or "reset" in message:
                self.reason = "connection_reset"
            elif (
                isinstance(cause, TimeoutError | httpx.ConnectTimeout)
                or "timeout" in message
                or "timed out" in message
            ):
                self.reason = "timeout"
            elif isinstance(cause, ssl.SSLError) or any(
                t in message for t in ("ssl", "tls", "handshake")
            ):
                self.reason = "tls"
            else:
                self.reason = "connection_refused"
        elif (
            isinstance(cause, (TimeoutError, httpx.TimeoutException))
            or "timeout" in message
            or "timed out" in message
        ):
            self.category, self.reason = "slow_or_server_error", "timeout"
        elif page and is_script_shell(page):
            self.category, self.reason = "script_shell", "unknown"
        elif page and not page.is_empty():
            self.category, self.reason = "blocked", "blocked"


def _network_failure(exc: EngineError) -> str | None:
    """Recognize httpx/socket causes and curl's connection error codes."""
    # A browser can still open a site rejected by the local certificate store.
    error: BaseException | None = exc
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if (
            isinstance(error, ssl.SSLCertVerificationError)
            or "CERTIFICATE_VERIFY_FAILED" in str(error).upper()
            or getattr(error, "code", None) == 60
        ):
            return "certificate"
        error = getattr(error, "cause", None) or error.__cause__ or error.__context__
    cause = exc.cause or exc.__cause__
    if exc.status_code is not None or getattr(
        getattr(cause, "response", None), "status_code", None
    ):
        return None
    if (
        isinstance(cause, socket.gaierror)
        or isinstance(getattr(cause, "__cause__", None), socket.gaierror)
        or getattr(cause, "code", None) == 6
    ):
        return "dns"
    message = exc.message.lower()
    if any(
        s in message
        for s in (
            "name or service not known",
            "nodename nor servname",
            "could not resolve host",
            "getaddrinfo failed",
            "temporary failure in name resolution",
        )
    ):
        return "dns"
    if (
        isinstance(cause, (httpx.ConnectError, httpx.ConnectTimeout, ConnectionError, ssl.SSLError))
        or getattr(cause, "code", None) in (7, 35)
        or any(
            s in message
            for s in (
                "connection reset",
                "failed to connect",
                "connection timed out",
                "connection timeout",
                "connect timeout",
                "resolving timed out",
                "connection refused",
                "ssl connect error",
                "tls handshake",
            )
        )
    ):
        return "connect"
    return None


def _missing_browser(exc: EngineError) -> bool:
    return isinstance(exc.cause or exc.__cause__, FileNotFoundError) or any(
        marker in exc.message.lower()
        for marker in (
            "executable doesn't exist",
            "executable does not exist",
            "cannot find chrome binary",
            "browser executable not found",
            "browser not found",
            "chrome not found",
            "browser is not installed",
            "playwright install",
            "camoufox fetch",
            "binary not found",
        )
    )


def _public_keenable(opts: ScrapeOptions, policy: Policy) -> bool:
    return (
        (not opts.engines and opts.mode == "free")
        or not os.getenv("KEENABLE_API_KEY")
        or not policy.paid_allowed
    )


def _copy_available(
    pool: EnginePool, opts: ScrapeOptions, policy: Policy, remaining_cost: float
) -> bool:
    if isinstance(pool, _BatchPool) and pool.cooling("keenable"):
        return False
    engine = pool.get("keenable")
    return engine.is_available() and (
        _public_keenable(opts, policy) or engine.CAPABILITIES.estimated_cost_usd <= remaining_cost
    )


def _remote_available(names: tuple[str, ...], policy: Policy, remaining_cost: float) -> bool:
    for name in names:
        if name in _LOCAL:
            continue
        try:
            cls = get_engine(name)
        except (KeyError, ImportError):
            continue
        caps = cls.CAPABILITIES
        if not policy.paid_allowed and (caps.requires_api_key or caps.estimated_cost_usd):
            continue
        if (caps.estimated_cost_usd or 0) <= remaining_cost and cls().is_available():
            return True
    return False


# ---------------------------------------------------------------------------
# Unified per-engine gate helper
# ---------------------------------------------------------------------------


def _billable(engine: type[ScrapeEngine]) -> bool:
    caps = engine.CAPABILITIES
    return bool(caps.requires_api_key or caps.estimated_cost_usd or caps.bills_failed_attempts)


def _free_race(step: RaceStep) -> bool:
    if (
        step.budget_accounting != "winner_only"
        or step.winner_policy != "first_non_suspicious"
        or step.cancel_policy != "cancel_immediately"
        or step.estimated_cost_usd
    ):
        return False
    try:
        return all(not _billable(get_engine(name)) for name in step.engines)
    except (KeyError, ImportError):
        return False


async def _attempt_engine(
    engine_name: str,
    route: _Route,
    opts: ScrapeOptions,
    policy: Policy,
    budget_cost_usd: float,
    budget_engines_tried: set[str],
    dedup_seen: set[str],
    max_engines: int,
    max_cost_usd: float,
    failures: list[str],
    attempts: list[ScrapeAttempt],
    proxy_pool: SessionPool | None = None,
    live_left: float | None = None,
) -> _AttemptResult:
    """Try one engine through all gates.

    Returns an ``_AttemptResult`` describing what happened.  The caller must
    add ``result.cost_delta`` and ``result.elapsed_delta`` to its running
    budget accumulators.

    Two sets are maintained by the caller and mutated here:
    - ``dedup_seen``: every canonical name ever encountered (prevents retrying
      unavailable/skipped engines when the same name appears twice in the list).
    - ``budget_engines_tried``: only engines that were actually invoked (passed
      gates 1-6 and had ``engine.scrape()`` called). The ``max_engines`` ceiling
      is checked against this set so unavailable engines don't consume slots.

    Gates checked in order (first failure wins):
    1. Registry lookup — unknown name → skip (keep walking).
    2. Dedup by canonical NAME — already seen → skip (keep walking).
    3. Policy gate — paid_not_allowed → skip (keep walking).
    3b. Policy gate — legal_constraints_blocked → skip (keep walking).
    3c. Policy gate — geography_required → skip (keep walking).
    4. Max-engines budget — ceiling reached → stop walk.
    5. Cost budget — would exceed max_cost_usd → stop walk.
    6. Availability — engine.is_available() → skip (keep walking).
    6b. Probe cache — prior probe returned False → skip (keep walking).
    7. Invoke engine.scrape(). A redirect scope violation raises AllEnginesFailed.
    8. Quality checks — empty / suspicious → skip (keep walking).
    9. Winner — return result (stop walk).
    """

    def skip(name: str, kind: str, message: str = "") -> _AttemptResult:
        attempts.append(ScrapeAttempt(name, kind, message=message))
        failures.append(f"{name}:{kind}" + (f":{message}" if message else ""))
        return _AttemptResult(result=None, keep_walking=True)

    url = route.url
    # 1. Registry lookup
    try:
        engine_cls = get_engine(engine_name)
    except KeyError:
        logger.debug("router: unknown engine=%s", engine_name)
        return skip(engine_name, "unknown")

    canonical = engine_cls.NAME

    # 2. Dedup — use dedup_seen (covers unavailable + invoked engines alike)
    if canonical in dedup_seen:
        logger.debug("router: skip already-tried engine=%s", canonical)
        return _AttemptResult(result=None, keep_walking=True)

    if route.copies_only and not opts.engines and canonical not in (*_COPIES, "wayback"):
        return skip(canonical, "no_connection")
    free = not opts.engines and opts.mode == "free"
    public_fetch = canonical == "keenable" and _public_keenable(opts, policy)
    if public_fetch:
        opts = opts.with_updates(extra={**opts.extra, "keenable_keyless": True})
    if (
        not opts.engines
        and (route.copies_only or opts.mode == "copy_first")
        and canonical in _COPIES
    ):
        opts = opts.with_updates(
            extra={"keenable_max_age_hours": -1, "exa_maxAgeHours": -1, **opts.extra}
        )
    local_browser = canonical in _LOCAL - _HTTP
    if local_browser and route.connection_failures == _HTTP:
        return skip(canonical, "same_ip_failure")
    if local_browser and route.missing and route.browser_tried:
        return skip(canonical, "checking_not_found")

    # 3. Policy gate — check per-engine capabilities, not step metadata
    if (
        (free or not policy.paid_allowed)
        and not public_fetch
        and (engine_cls.CAPABILITIES.requires_api_key or engine_cls.CAPABILITIES.estimated_cost_usd)
    ):
        logger.debug("router: skip engine=%s reason=paid_not_allowed", canonical)
        return skip(canonical, "skipped", "paid_not_allowed")

    # 3b. Policy gate — legal_constraints
    if policy.legal_constraints_blocked:
        blocked = set(engine_cls.CAPABILITIES.legal_constraints) & set(
            policy.legal_constraints_blocked
        )
        if blocked:
            logger.debug("router: skip engine=%s reason=legal:%s", canonical, sorted(blocked))
            return skip(canonical, "skipped", f"legal:{sorted(blocked)}")

    # 3c. Policy gate — geography_required.
    # Empty geography=() means "global / no preference" — those engines pass.
    # Only block engines that declare a non-empty geography that excludes the
    # required region.
    if (
        policy.geography_required
        and engine_cls.CAPABILITIES.geography  # non-empty → engine has a declared region
        and policy.geography_required not in engine_cls.CAPABILITIES.geography
    ):
        logger.debug(
            "router: skip engine=%s reason=geography:%s", canonical, policy.geography_required
        )
        return skip(canonical, "skipped", f"geography:{policy.geography_required}")

    # 4. Max-engines budget
    if len(budget_engines_tried) >= max_engines:
        logger.info("router: walk halted budget=max_engines")
        failures.append("budget:max_engines")
        return _AttemptResult(result=None, keep_walking=False)

    # 5. Cost budget — use engine CAPABILITIES fields to build the cost estimate
    # (P1 #3: use the engine's own avg_response_mb_estimate for gb-billed engines).
    # Always call estimate_step_cost via a synthetic SequentialStep so the routing
    # logic goes through one code path.  The cost / billing_unit come from the
    # engine's CAPABILITIES (not the ladder step), which is the authority for
    # per-engine costs.
    # Cost-too-high is per-engine, not walk-wide: a cheaper engine downstream
    # may still be tried, so we skip this engine but keep walking.
    engine_mb = engine_cls.CAPABILITIES.avg_response_mb_estimate
    _cost_step = SequentialStep(
        engine=canonical,
        estimated_cost_usd=float(engine_cls.CAPABILITIES.estimated_cost_usd or 0.0),
        billing_unit=engine_cls.CAPABILITIES.billing_unit,
    )
    engine_cost = 0.0 if public_fetch else estimate_step_cost(_cost_step, avg_response_mb=engine_mb)
    if budget_cost_usd + engine_cost > max_cost_usd:
        logger.debug("router: skip engine=%s reason=budget:cost", canonical)
        return skip(canonical, "skipped", "budget:cost")

    # 6. Availability — checked BEFORE crediting the budget counter.
    # Unavailable engines are added to dedup_seen (so duplicates in the list
    # are still collapsed), but NOT to budget_engines_tried — max_engines counts
    # only engines that are actually invoked, not ones that never ran.
    batch = route.pool if isinstance(route.pool, _BatchPool) else None
    engine = route.pool.get(engine_name)
    if not engine.is_available():
        logger.debug("router: skip engine=%s not available", canonical)
        dedup_seen.add(canonical)
        return skip(canonical, "unavailable")

    # 6b. Probe cache (P1 #7) — skip engine if a prior probe returned False;
    # run the probe (once per scope) if no cached result exists yet.
    # A cached False means the engine is known-bad for this URL/domain/session;
    # a cached True (or no probe defined) means proceed.
    cache_key = _probe_scope_key(engine_cls, url)
    if cache_key is not None:
        cached_probe = _PROBE_CACHE.get(cache_key)
        if cached_probe is False:
            logger.debug("router: probe cache says skip engine=%s for %s", canonical, url)
            dedup_seen.add(canonical)
            return skip(canonical, "probe_cache_skip")
        if cached_probe is None and hasattr(engine, "probe"):
            probe_ok = await engine.probe(url)
            _PROBE_CACHE[cache_key] = probe_ok
            if not probe_ok:
                logger.debug("router: probe failed engine=%s for %s", canonical, url)
                dedup_seen.add(canonical)
                return skip(canonical, "probe_failed")

    if (
        live_left is not None
        and live_left < opts.timeout_s
        and _copy_available(route.pool, opts, policy, max_cost_usd - budget_cost_usd)
    ):
        if live_left <= 0:
            return skip(canonical, "copy_reserve")
        opts = opts.with_updates(timeout_s=live_left)

    # Mark as seen and as tried before the call so errors still count.
    dedup_seen.add(canonical)
    budget_engines_tried.add(canonical)

    polite_fallback = opts.polite and canonical != "requests"
    if polite_fallback:
        opts = opts.with_updates(
            polite=False, extra={"same_host_redirect_scope": {"root": url}, **opts.extra}
        )
    # Automatic free steps must stay free even with credentials in the env file.
    if not policy.paid_allowed or not opts.engines or max_cost_usd <= budget_cost_usd:
        if canonical == "jina":
            opts = opts.with_updates(extra={**opts.extra, "jina_keyless": True})
        elif canonical == "cloakbrowser":
            opts = opts.with_updates(extra={**opts.extra, "2captcha_api_key": None})

    # 7-9. Invoke (optionally rotating exit IPs) + quality gate.
    #
    # When a proxy rotation pool is active AND the engine reads the unified
    # ``proxy`` option, a blocked / failed response retries the SAME engine
    # behind a fresh exit IP (up to ``proxy_max_rotations`` times) before the
    # walk escalates to the next, more expensive tier — the "proxy over proxy"
    # layer. When no pool is active the loop runs exactly once with the caller's
    # opts, reproducing the original single-shot behavior.
    #
    # Post-call accounting uses the higher of estimated vs reported cost so that
    # engines that overspend (ScrapingBee extra credits, Cloudflare 2-request
    # fallback) actually deplete the budget; costs accumulate across rotations.
    use_rotation = proxy_pool is not None and "proxy" in engine_cls.SUPPORTED_OPTIONS
    max_rotations = (
        int(opts.extra.get("proxy_max_rotations", _DEFAULT_PROXY_ROTATIONS)) if use_rotation else 0
    )

    total_cost = 0.0
    total_elapsed = 0.0
    rotation = 0
    provider_retries = 0
    loop = asyncio.get_running_loop()
    while True:
        session = None
        call_opts = opts
        if use_rotation and proxy_pool is not None:
            session = proxy_pool.acquire()
            if session is None:
                # Pool exhausted. Never silently fall back to the real IP against
                # the caller's clear intent to proxy — skip this engine instead.
                if rotation == 0:
                    budget_engines_tried.discard(canonical)
                    attempts.append(ScrapeAttempt(canonical, "proxy_pool_exhausted"))
                    failures.append(f"{canonical}:proxy_pool_exhausted")
                break
            call_opts = opts.with_updates(proxy=session.proxy)

        # 7. The engine deadline pauses for pacing. Retry backoff still costs time.
        if provider_retries or (route.dns_retried and total_elapsed):
            call_opts = call_opts.with_updates(
                timeout_s=max(0, opts.timeout_s - total_elapsed / 1000)
            )
        group = "http" if canonical in _HTTP else "browsers" if local_browser else canonical
        # A crawl shares one paid slot across pages, including different providers.
        slot: asyncio.Lock | asyncio.Semaphore | None = (
            route.pool.paid_slot if _billable(engine_cls) else None
        )
        if batch:
            slot = batch.slot(group)
        try:
            async with slot or nullcontext():
                if batch and batch.cooling(canonical):
                    budget_engines_tried.discard(canonical)
                    return skip(canonical, "provider_cooldown")
                if batch and canonical == "flowda":
                    call_opts = call_opts.with_updates(extra={**call_opts.extra, "_batch": True})
                if polite_fallback and canonical in _LOCAL:
                    from scrapefold.crawler.polite import paced_reader

                    result = await paced_reader(engine, url, call_opts)
                else:
                    result = await engine.scrape(url, call_opts)
                if batch and canonical not in _LOCAL and result.status_code == 429:
                    batch.cool(canonical, None)
        except (RobotsDisallowed, PoliteWaitTooLong):
            raise
        except RedirectScopeViolation as exc:
            # SSRF guard: a different exit IP would follow the same off-host
            # redirect, so terminate the walk regardless of rotation.
            target = exc.target or exc.message
            logger.warning(
                "router: redirect_offhost url=%s target=%s — walk terminated", url, target
            )
            attempts.append(ScrapeAttempt(canonical, "redirect_offhost", message=target))
            failures.append(f"{canonical}:redirect_offhost:{target}")
            raise AllEnginesFailed(url, failures, target=exc.target, attempts=attempts) from exc
        except RobotsUnavailable as exc:
            attempts.append(ScrapeAttempt(canonical, "error", exc.robots_status, exc.message))
            failures.append(f"{canonical}:error:{exc.message}")
            raise AllEnginesFailed(url, failures, attempts=attempts) from exc
        except EngineError as exc:
            if local_browser and _missing_browser(exc):
                budget_engines_tried.discard(canonical)
                return skip(canonical, "unavailable", "missing_browser")
            # If the underlying cause is an ImportError the SDK is not installed.
            # Treat that as "unavailable" — no paid call was made so no cost is
            # credited and the slot is NOT consumed.
            if isinstance(exc.__cause__, ImportError):
                import_exc: ImportError = exc.__cause__
                budget_engines_tried.discard(canonical)
                mod = import_exc.name or str(import_exc)
                logger.debug("router: skip engine=%s reason=missing_sdk:%s", canonical, mod)
                attempts.append(
                    ScrapeAttempt(canonical, "unavailable", message=f"missing_sdk:{mod}")
                )
                failures.append(f"{canonical}:unavailable:missing_sdk:{mod}")
                return _AttemptResult(
                    result=None,
                    keep_walking=True,
                    cost_delta=total_cost,
                    elapsed_delta=total_elapsed,
                )
            attempts.append(
                ScrapeAttempt(canonical, "error", getattr(exc, "status_code", None), exc.message)
            )
            route.record(canonical, exc.status_code, exc)
            # Credit cost even on error — the paid request was made.
            total_cost += engine_cost
            total_elapsed += float(exc.elapsed_ms)
            if route.missing and engine_cost > 0:
                failures.append(f"{canonical}:error:{exc.message}")
                raise AllEnginesFailed(url, failures, attempts=attempts) from exc
            if local_browser:
                route.browser_tried = True
            if canonical in _HTTP and not opts.proxy and proxy_pool is None:
                failure = _network_failure(exc)
                if failure == "dns":
                    failures.append(f"{canonical}:error:{exc.message}")
                    host = httpx.URL(url).host
                    if route.dns_retried or not host or ":" in host:
                        raise AllEnginesFailed(url, failures, attempts=attempts) from exc
                    alternate = host[4:] if host.startswith("www.") else "www." + host
                    url = route.url = str(httpx.URL(url).copy_with(host=alternate))
                    route.dns_retried = True
                    continue
                if failure == "connect":
                    route.connection_failures.add(canonical)
            provider_overloaded = exc.status_code in (429, 503)
            if batch and canonical not in _LOCAL:
                cause = exc.cause or exc.__cause__
                if (
                    exc.status_code == 429
                    or getattr(cause, "status_code", None) == 429
                    or (exc.status_code == 503 and exc.retry_after_s is not None)
                    or "rate limit" in exc.message.lower()
                    or "http 429" in exc.message.lower()
                ):
                    batch.cool(canonical, exc.retry_after_s)
                    provider_overloaded = True
            if (
                provider_overloaded
                and not batch
                and canonical != "wayback"
                and not route.missing
                and provider_retries < 2
                and budget_cost_usd + total_cost + engine_cost <= max_cost_usd
            ):
                delay = exc.retry_after_s if exc.retry_after_s is not None else 2**provider_retries
                limit = opts.polite_max_wait_s
                if (
                    limit is None or delay <= limit
                ) and total_elapsed / 1000 + delay < opts.timeout_s:
                    provider_retries += 1
                    started = loop.time()
                    await asyncio.sleep(delay)
                    total_elapsed += (loop.time() - started) * 1000
                    continue
            if session is not None and proxy_pool is not None:
                proxy_pool.report(session, blocked=True)
            if (
                not provider_overloaded
                and use_rotation
                and rotation < max_rotations
                and proxy_pool is not None
                and proxy_pool.usable()
            ):
                rotation += 1
                logger.debug("router: rotate exit IP after error engine=%s", canonical)
                continue
            failures.append(f"{canonical}:error:{exc.message}")
            return _AttemptResult(
                connect_timeout=canonical == "requests"
                and isinstance(exc.__cause__ or exc.cause, httpx.ConnectTimeout),
                result=None,
                keep_walking=True,
                cost_delta=total_cost,
                elapsed_delta=total_elapsed,
            )

        if local_browser:
            route.browser_tried = True
        # 8. Quality checks
        actual_cost = max(engine_cost, float(result.cost_usd or 0.0))
        total_cost += actual_cost
        total_elapsed += float(result.elapsed_ms)
        is_empty = result.is_empty()
        warning = result.meta.get("target_warning")
        is_blocked = bool(warning) or is_empty or is_suspicious(result)
        if opts.extra.get("classifieds_listing"):
            from scrapefold.classifieds import parse_listing

            cards, more = parse_listing(url, result.html or "")
            if cards and (result.status_code or 200) < 400:
                result = replace(result, json={"items": cards, "next": more})
                is_blocked = False
            else:
                is_blocked = True
        if result.copy_too_old(opts.max_copy_age_days):
            attempts.append(ScrapeAttempt(canonical, "stale_copy"))
            failures.append(f"{canonical}:stale_copy")
            return _AttemptResult(None, True, cost_delta=total_cost, elapsed_delta=total_elapsed)
        if session is not None and proxy_pool is not None:
            proxy_pool.report(session, blocked=is_blocked)
        if is_blocked:
            reason = "empty" if is_empty else "suspicious"
            status = (
                result.meta.get("target_status_code")
                if result.meta.get("target_warning")
                else result.status_code
            )
            attempts.append(
                ScrapeAttempt(canonical, reason, status, result.meta.get("target_warning", ""))
            )
            route.record(canonical, status, page=result)
            # A local 404 may be a block. Allow just one paid confirmation.
            if route.missing and engine_cost > 0:
                failures.append(f"{canonical}:{reason}")
                raise AllEnginesFailed(url, failures, attempts=attempts)
            if (
                use_rotation
                and rotation < max_rotations
                and proxy_pool is not None
                and proxy_pool.usable()
            ):
                rotation += 1
                logger.debug("router: rotate exit IP after %s engine=%s", reason, canonical)
                continue
            failures.append(
                f"{canonical}:{reason}:{warning}" if warning else f"{canonical}:{reason}"
            )
            return _AttemptResult(
                result=None,
                keep_walking=True,
                cost_delta=total_cost,
                elapsed_delta=total_elapsed,
                # A listing needs card HTML even when the page looks usable.
                blocked=None if opts.extra.get("classifieds_listing") else result,
            )

        # 9. Winner
        meta = {"content_source": "live", **result.meta}
        if meta["content_source"] != "live" and not meta.get("copy_date"):
            meta["copy_undated"] = True
        result = replace(result, meta=meta)
        attempts.append(ScrapeAttempt(canonical, "success", result.status_code))
        return _AttemptResult(
            result=result, keep_walking=False, cost_delta=total_cost, elapsed_delta=total_elapsed
        )

    # Rotations exhausted (or pool drained mid-walk) without a good result —
    # escalate to the next tier rather than giving up the whole walk.
    if rotation > 0:
        failures.append(f"{canonical}:proxy_rotations_exhausted")
    return _AttemptResult(
        result=None, keep_walking=True, cost_delta=total_cost, elapsed_delta=total_elapsed
    )


# ---------------------------------------------------------------------------
# Public walk entry point
# ---------------------------------------------------------------------------


async def walk(
    url: str,
    opts: ScrapeOptions | None = None,
    pool: EnginePool | None = None,
) -> ScrapeResult:
    """Walk the resolved ladder and return the first non-empty result.

    If ``opts.engines`` is non-empty, those engine names are tried in order
    instead of the default per-site-class ladder.  Duplicate names (by
    canonical ``engine_cls.NAME``) are skipped after the first attempt.

    Raises ``AllEnginesFailed`` if every step fails or is skipped.

    Free races cancel and drain losers before returning. Polite walks and
    walks using proxy rotation keep their sequential scheduling.

    Parameters
    ----------
    pool:
        Caller-owned :class:`~scrapefold.pool.EnginePool`.  When ``None``
        (default), an ephemeral pool is created and closed after the walk
        regardless of outcome.  When provided, the caller is responsible for
        calling ``pool.aclose()``.
    """
    ensure_env_loaded()
    _caller_owns_pool = pool is not None
    if pool is None:
        pool = EnginePool()
    opts = opts or ScrapeOptions()
    route = _Route(url, pool)
    try:
        return await _walk_inner(url, opts, route)
    except AllEnginesFailed as exc:
        exc.reason = route.reason
        if route.missing:
            exc.reason = "not_found"
        elif any(f.startswith("budget:") for f in exc.failures) or (
            route.reason == "unknown" and any("budget:cost" in f for f in exc.failures)
        ):
            exc.reason = "budget"
        raise
    finally:
        if not _caller_owns_pool:
            await pool.aclose()


async def _walk_inner(
    url: str,
    opts: ScrapeOptions,
    route: _Route,
) -> ScrapeResult:
    """Internal walk implementation; pool lifecycle managed by caller (``walk``)."""
    failures: list[str] = []
    attempts: list[ScrapeAttempt] = []
    if opts.polite and opts.engines:
        readers = tuple(name for name in opts.engines or () if name != "requests")
        opts = opts.with_updates(engines=("requests", *readers))
    # Proxy rotation layer ("proxy over proxy"): None unless the caller supplied
    # opts.proxies or a pre-built extra["proxy_pool"]. Shared across the walk so a
    # session retired by one engine stays retired for the rest of the walk.
    site_class = classify_url(url)
    proxy_pool = _resolve_session_pool(opts)
    if site_class in ("geofenced", "classifieds") or (opts.country or "").lower() == "ru":
        country = opts.country or "ru"
        if country.lower() == "ru" and not opts.proxy and proxy_pool is None:
            opts = opts.with_updates(proxy=os.getenv("SCRAPEFOLD_RU_PROXY") or None)
        opts = opts.with_updates(country=country)

    # -----------------------------------------------------------------------
    # opts.engines override path
    # -----------------------------------------------------------------------
    if opts.engines:
        policy_override = _resolve_policy(opts, site_class)
        max_cost_usd_override = float(opts.extra.get("max_cost_usd", _DEFAULT_MAX_COST_USD))
        max_engines_override = int(opts.extra.get("max_engines", _DEFAULT_MAX_ENGINES))

        cost_accum: float = 0.0
        elapsed_accum_ms: float = 0.0
        # budget_tried: engines actually invoked (counts toward max_engines).
        # dedup_seen: all canonicals encountered (prevents re-attempting unavailable ones).
        budget_tried: set[str] = set()
        dedup_seen: set[str] = set()

        for index, name in enumerate(opts.engines):
            # Elapsed-time budget (checked before any engine work).
            if elapsed_accum_ms >= opts.timeout_s * 1000:
                logger.info("router: walk halted budget=timeout (override path)")
                failures.append("budget:timeout")
                break

            # Dedup: emit :duplicate tag and skip before calling the helper.
            # We resolve the canonical name here so the tag is accurate.
            try:
                _cls = get_engine(name)
                _canon = _cls.NAME
            except KeyError:
                _canon = name  # unknown — helper will record :unknown

            if _canon in dedup_seen:
                logger.debug("router: skip engine=%s reason=duplicate", _canon)
                attempts.append(ScrapeAttempt(_canon, "duplicate"))
                failures.append(f"{_canon}:duplicate")
                continue

            call_opts = _with_remaining_timeout(
                opts, elapsed_accum_ms, reserve=name == "requests" and index + 1 < len(opts.engines)
            )
            if opts.polite and name != "requests" and "requests" not in budget_tried:
                break
            attempt = await _attempt_engine(
                engine_name=name,
                route=route,
                opts=call_opts,
                policy=policy_override,
                budget_cost_usd=cost_accum,
                budget_engines_tried=budget_tried,
                dedup_seen=dedup_seen,
                max_engines=max_engines_override,
                max_cost_usd=max_cost_usd_override,
                failures=failures,
                attempts=attempts,
                proxy_pool=proxy_pool,
            )

            cost_accum += attempt.cost_delta
            elapsed_accum_ms += attempt.elapsed_delta

            if attempt.result is not None:
                return replace(attempt.result, failures=failures, attempts=attempts)
            if not attempt.keep_walking:
                break

        raise AllEnginesFailed(url=url, failures=failures, attempts=attempts)

    # -----------------------------------------------------------------------
    # Default ladder path
    # -----------------------------------------------------------------------
    policy = _resolve_policy(opts, site_class)
    ladder = get_ladder(site_class)
    budget = WalkBudget(visited_site_classes={site_class})
    # Separate dedup set so unavailable engines don't consume budget slots.
    # budget.engines_tried = actually invoked; ladder_dedup_seen = all encountered.
    ladder_dedup_seen: set[str] = set()

    max_engines = int(opts.extra.get("max_engines", _DEFAULT_MAX_ENGINES))
    max_cost_usd = float(opts.extra.get("max_cost_usd", _DEFAULT_MAX_COST_USD))

    general = ladder is _GENERAL_LADDER
    extras = extra_engines()
    ladder = with_extra_browsers(ladder, extras)
    ladder_steps = list(ladder)
    if general:
        ladder_steps = ladder_steps[:2]
        if opts.mode == "copy_first":
            ladder_steps = list(general_steps("copy_first", "other", False)[:2]) + ladder_steps
    elif site_class.endswith("_protected"):
        ladder_steps = [ladder[0], *general_steps(opts.mode, "blocked", opts.allow_archive, extras)]
    if opts.polite and flatten_ladder(tuple(ladder_steps))[:1] != ("requests",):
        ladder_steps.insert(0, SequentialStep(engine="requests", max_timeout_s=8))

    async def try_engine(engine_name: str, step_cap_s: float | None) -> _AttemptResult:
        if (
            not general
            and engine_name in _LOCAL
            and _remote_available(
                flatten_ladder(tuple(ladder_steps[step_index:])),
                policy,
                max_cost_usd - budget.cost_usd,
            )
        ):
            local_left = opts.timeout_s / 2 - budget.elapsed_ms / 1000
            if local_left <= 0 and engine_name != "requests":
                attempts.append(ScrapeAttempt(engine_name, "remote_reserve"))
                return _AttemptResult(None, True)
            step_cap_s = min(step_cap_s or opts.timeout_s, local_left)
        call_opts = _with_remaining_timeout(
            opts,
            budget.elapsed_ms,
            cap_s=step_cap_s,
            reserve=engine_name == "requests" and step_index < len(ladder_steps),
        )
        if general and engine_name in _HTTP:
            call_opts = call_opts.with_updates(extra={**opts.extra, "_connect_timeout_s": 5})
        routed = general or site_class.endswith("_protected")
        if routed and engine_name == "exa" and not route.copies_only and opts.mode != "copy_first":
            call_opts = call_opts.with_updates(extra={"exa_maxAgeHours": 0, **opts.extra})
        # The HTTP prefix runs before the failure-specific tail is known.
        live_left = None
        if (
            routed
            and not route.missing
            and opts.mode != "copy_first"
            and "keenable" not in ladder_dedup_seen
            and len(budget.engines_tried) + 1 < max_engines
            and (
                engine_name in _HTTP
                or "keenable" in flatten_ladder(tuple(ladder_steps[step_index:]))
            )
            and (engine_name != "requests" or opts.timeout_s > 8)
        ):
            live_left = opts.timeout_s - budget.elapsed_ms / 1000 - 8
        return await _attempt_engine(
            engine_name=engine_name,
            route=route,
            live_left=live_left,
            opts=call_opts,
            policy=policy,
            budget_cost_usd=budget.cost_usd,
            budget_engines_tried=budget.engines_tried,
            dedup_seen=ladder_dedup_seen,
            max_engines=max_engines,
            max_cost_usd=max_cost_usd,
            failures=failures,
            attempts=attempts,
            proxy_pool=proxy_pool,
        )

    step_index = 0
    while step_index < len(ladder_steps):
        step = ladder_steps[step_index]
        step_index += 1
        if not isinstance(step, SequentialStep | RaceStep):
            logger.debug("router: skip unknown step type: %r", step)
            continue
        # P1 #1: a step may declare a budget reset (e.g. a user-blessed
        # expensive tier gets fresh headroom). No ladder sets this today, so
        # the default "inherit" keeps the walk byte-for-byte unchanged.
        _apply_budget_mode(budget, step.budget_mode)

        step_started_ms = budget.elapsed_ms
        if (
            isinstance(step, RaceStep)
            and not opts.polite
            and not opts.proxy
            and proxy_pool is None
            and not route.missing
            and 1 < len(step.engines) <= max_engines - len(budget.engines_tried)
            and _free_race(step)
        ):
            groups = [step.engines]
        else:
            groups = [(name,) for name in step_engines(step)]

        for group in groups:
            engine_name = group[0]
            if opts.polite and engine_name != "requests" and "requests" not in budget.engines_tried:
                raise AllEnginesFailed(url, failures, attempts=attempts)
            # Elapsed-time budget check (per-engine, mirrors override path).
            if budget.elapsed_ms >= opts.timeout_s * 1000:
                logger.info("router: walk halted budget=timeout (ladder path)")
                failures.append("budget:timeout")
                raise AllEnginesFailed(url=url, failures=failures, attempts=attempts)
            # Serial fallbacks share the same step cap as simultaneous members.
            step_cap_s: float | None = None
            if step.max_timeout_s is not None:
                step_cap_s = int(step.max_timeout_s - (budget.elapsed_ms - step_started_ms) / 1000)
                if step_cap_s < 1:
                    attempts.append(ScrapeAttempt(engine_name, "step_timeout"))
                    failures.append(f"{engine_name}:step_timeout")
                    break

            if len(group) == 1:
                outcomes = [await try_engine(engine_name, step_cap_s)]
            else:
                tasks = [asyncio.create_task(try_engine(name, step_cap_s)) for name in group]
                try:
                    for done in asyncio.as_completed(tasks):
                        outcome = await done
                        if outcome.result is not None:
                            outcomes = [outcome]
                            break
                    else:
                        outcomes = [task.result() for task in tasks]
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)

            # Concurrent misses share one interval. Keep ladder order for reclassification.
            budget.cost_usd += sum(item.cost_delta for item in outcomes)
            budget.elapsed_ms += int(max(item.elapsed_delta for item in outcomes))

            if outcomes[0].result is not None:
                return replace(outcomes[0].result, failures=failures, attempts=attempts)
            if any(not item.keep_walking for item in outcomes):
                raise AllEnginesFailed(url=url, failures=failures, attempts=attempts)

            # SCRAPEFOLD-2: a block page that matches an anti-bot vendor
            # signature moves the walk onto that vendor's ladder. Engines
            # already tried stay deduped; the loop guard caps the hops.
            if general and engine_name == "impersonate" and route.missing:
                ladder_steps.extend(ladder[2:])
            if route.missing or (general and engine_name not in _HTTP):
                continue
            for outcome in outcomes:
                new_class = _reclassify(
                    outcome.blocked,
                    budget,
                    connect_timeout=outcome.connect_timeout and bool(opts.country),
                )
                if new_class is not None:
                    break
            if new_class is not None:
                failures.append(f"reclassified:{site_class}->{new_class}")
                site_class = new_class
                policy = _resolve_policy(opts, site_class)
                if not general or new_class == "geofenced":
                    general = False
                    ladder_steps = list(with_extra_browsers(get_ladder(site_class), extras))
                    step_index = 0
                    break
            if general and engine_name == "impersonate":
                reason = "blocked" if site_class.endswith("_protected") else route.category
                ladder_steps.extend(general_steps(opts.mode, reason, opts.allow_archive, extras))

    raise AllEnginesFailed(url=url, failures=failures, attempts=attempts)


def _with_remaining_timeout(
    opts: ScrapeOptions, elapsed_ms: float, *, cap_s: float | None = None, reserve: bool = False
) -> ScrapeOptions:
    """Hand the engine only what is left of the walk's ``timeout_s`` (SCRAPEFOLD-18).

    Without this every engine got the full ``timeout_s`` and a late step could
    push one ``scrape()`` far past it. Floor of 1 s: the walk-level check has
    already stopped the walk when nothing is left.
    """
    left = opts.timeout_s - elapsed_ms / 1000
    remaining: float = max(1, int(left))
    if cap_s is not None:
        remaining = min(remaining, cap_s)
    if reserve:
        # Keep up to five seconds for a fallback if Requests consumes its whole slice.
        return opts.with_updates(timeout_s=min(remaining, left - min(5, left / 2)))
    if remaining >= opts.timeout_s:
        return opts
    return opts.with_updates(timeout_s=remaining)


def _reclassify(
    blocked: ScrapeResult | None, budget: WalkBudget, *, connect_timeout: bool = False
) -> SiteClass | None:
    """Return the vendor SiteClass a blocked response points to, or ``None``.

    Skips classes already visited (A→B→A ping-pong) and stops once
    ``WalkBudget.MAX_RECLASSIFICATIONS`` hops have been made.
    """
    if budget.reclassifications >= WalkBudget.MAX_RECLASSIFICATIONS:
        return None
    if connect_timeout:
        target: SiteClass | None = "geofenced"
    elif blocked is not None:
        meta = blocked.meta or {}
        target = reclassify_from_response(
            body=blocked.html or blocked.text,
            headers=meta.get("headers"),
            cookies=meta.get("cookies"),
            status_code=blocked.status_code,
        )
    else:
        return None
    if target is None or target in budget.visited_site_classes:
        return None
    budget.reclassifications += 1
    budget.visited_site_classes.add(target)
    return target


__all__ = ["walk"]
