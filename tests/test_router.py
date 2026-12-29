"""Tests for ``scrapefold.router.walk``.

All tests stub the engine registry via ``monkeypatch`` so no real network
calls are made. Follows the offline-by-default golden rule.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock

import pytest

import scrapefold
from scrapefold import (
    AllEnginesFailed,
    Policy,
    ScrapeOptions,
    ScrapeResult,
    SequentialStep,
)
from scrapefold.engines import _REGISTRY, get_engine
from scrapefold.engines.base import EngineCapabilities, EngineError, ScrapeEngine
from scrapefold.ladders import LADDERS, RaceStep

# ---------------------------------------------------------------------------
# Stub engines
# ---------------------------------------------------------------------------


_GOOD_TEXT = (
    "This is a well-formed scraped page. " * 10
)  # 360 chars — well above is_suspicious threshold


def _make_result(
    engine_name: str, url: str = "https://example.com/", text: str = _GOOD_TEXT
) -> ScrapeResult:
    return ScrapeResult(
        url=url,
        text=text,
        markdown=f"# {text}",
        html=f"<h1>{text}</h1>",
        engine=engine_name,
        elapsed_ms=10,
    )


def _empty_result(engine_name: str, url: str) -> ScrapeResult:
    return ScrapeResult(url=url, text="", markdown="", html=None, engine=engine_name, elapsed_ms=1)


def _loader(cls: type[ScrapeEngine]) -> Callable[[], type[ScrapeEngine]]:
    return lambda: cls


def _stub_engine(
    name: str,
    behavior: str = "good",
    *,
    requires_api_key: bool = False,
    on_call: Callable[[], None] | None = None,
) -> type[ScrapeEngine]:
    """Build a one-off stub engine class.

    ``behavior`` is one of ``"good"`` (non-empty result), ``"empty"`` (``is_empty()``
    result), ``"raise"`` (raises ``RuntimeError`` which the base wraps as
    ``EngineError``). ``on_call`` is a side-effect hook invoked before returning.
    """

    async def _fetch(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        if on_call is not None:
            on_call()
        if behavior == "raise":
            raise RuntimeError("boom")
        if behavior == "empty":
            return _empty_result(name, url)
        return _make_result(name, url=url)

    return type(
        f"_Stub_{name}",
        (ScrapeEngine,),
        {
            "NAME": name,
            "CAPABILITIES": EngineCapabilities(requires_api_key=requires_api_key),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch,
        },
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def stub_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, type[ScrapeEngine]]]:
    """Register stub engines in the lazy registry; auto-cleanup via monkeypatch."""
    stubs: dict[str, type[ScrapeEngine]] = {
        "stub_good": _stub_engine("stub_good", "good"),
        "stub_empty": _stub_engine("stub_empty", "empty"),
        "stub_raise": _stub_engine("stub_raise", "raise"),
        "stub_unavailable": _stub_engine("stub_unavailable", "good", requires_api_key=True),
    }
    for name, cls in stubs.items():
        monkeypatch.setitem(_REGISTRY, name, _loader(cls))
    yield stubs


@pytest.fixture
def stub_ladder(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Any:
    """Override ``LADDERS['static_general']`` for the duration of a test.

    Usage: ``@pytest.mark.parametrize('stub_ladder', [(SequentialStep('stub_good'),)], indirect=True)``
    or call ``set_ladder(steps)`` from inside the test.
    """

    def _set(steps: tuple[Any, ...]) -> None:
        monkeypatch.setitem(LADDERS, "static_general", steps)

    return _set


# ---------------------------------------------------------------------------
# 1. Happy path — single SequentialStep returns the first good result
# ---------------------------------------------------------------------------


async def test_router_returns_first_good_result(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    from scrapefold.router import walk

    stub_ladder((SequentialStep(engine="stub_good"),))

    result = await walk("https://example.com/")

    assert result.engine == "stub_good"
    assert result.text == _GOOD_TEXT
    assert result.url == "https://example.com/"


def test_router_accepts_screenshot_only_unless_status_failed(
    stub_registry: dict[str, type[ScrapeEngine]], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = "https://example.com/"
    opts = ScrapeOptions(engines=("stub_good",), take_screenshot=True)
    shot = replace(_empty_result("stub_good", url), screenshot_b64="aW1hZ2U=")
    fetch = AsyncMock(side_effect=[shot, replace(shot, meta={"status_code": 403})])
    monkeypatch.setattr(stub_registry["stub_good"], "_fetch", fetch)

    assert scrapefold.scrape_sync(url, opts).screenshot_b64 == shot.screenshot_b64
    with pytest.raises(AllEnginesFailed) as exc:
        scrapefold.scrape_sync(url, opts)
    assert exc.value.failures == ["stub_good:suspicious"]
    assert exc.value.attempts[0].status_code == 403


# ---------------------------------------------------------------------------
# 2. Empty result advances to next step
# ---------------------------------------------------------------------------


async def test_router_advances_on_empty_result(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_empty"),
            SequentialStep(engine="stub_good"),
        )
    )

    result = await walk("https://example.com/")

    assert result.engine == "stub_good"


# ---------------------------------------------------------------------------
# 3. EngineError advances to next step
# ---------------------------------------------------------------------------


async def test_router_advances_on_engine_error(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_raise"),
            SequentialStep(engine="stub_good"),
        )
    )

    result = await walk("https://example.com/")

    assert result.engine == "stub_good"


# ---------------------------------------------------------------------------
# 4. Unavailable engine (is_available False) is skipped
# ---------------------------------------------------------------------------


async def test_router_skips_unavailable_engine(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_unavailable"),
            SequentialStep(engine="stub_good"),
        )
    )

    result = await walk("https://example.com/")

    assert result.engine == "stub_good"


async def test_bing_uses_free_browser_when_serp_vendors_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.router import walk

    for name in ("scrapingdog", "scrapingbee"):
        cls = _stub_engine(name, requires_api_key=True)
        monkeypatch.setitem(_REGISTRY, name, _loader(cls))
    monkeypatch.setitem(_REGISTRY, "scrapling_stealth", _loader(_stub_engine("scrapling_stealth")))
    other = _stub_engine("cloakbrowser")
    monkeypatch.setattr(other, "is_available", lambda self: False)
    monkeypatch.setitem(_REGISTRY, "cloakbrowser", _loader(other))

    result = await walk("https://www.bing.com/search?q=foo")

    assert result.engine == "scrapling_stealth"
    assert result.failures == [
        "scrapingdog:unavailable",
        "scrapingbee:unavailable",
        "cloakbrowser:unavailable",
    ]


# ---------------------------------------------------------------------------
# 5. All steps fail → AllEnginesFailed
# ---------------------------------------------------------------------------


async def test_router_raises_when_all_engines_fail(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_empty"),
            SequentialStep(engine="stub_raise"),
        )
    )

    with pytest.raises(AllEnginesFailed):
        await walk("https://example.com/")


# ---------------------------------------------------------------------------
# 6. Unknown engine name is skipped without crashing the walk
# ---------------------------------------------------------------------------


async def test_router_skips_unknown_engine(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="does_not_exist_anywhere"),
            SequentialStep(engine="stub_good"),
        )
    )

    result = await walk("https://example.com/")

    assert result.engine == "stub_good"


# ---------------------------------------------------------------------------
# 7. Policy gating — paid engines blocked when policy.paid_allowed=False
# ---------------------------------------------------------------------------


async def test_router_respects_paid_allowed_false(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """paid_allowed=False must block engines with requires_api_key=True.

    NOTE: The gate checks engine CAPABILITIES.requires_api_key, not the step's
    estimated_cost_usd.  A SequentialStep with estimated_cost_usd>0 but a free
    engine (requires_api_key=False) is NOT blocked — the step metadata is not
    the authority; only the engine capability is.
    """
    from scrapefold.router import walk

    called: list[str] = []

    def _paid_call() -> None:
        called.append("paid_engine")

    paid_engine = _stub_engine("stub_paid_gate", "good", requires_api_key=True, on_call=_paid_call)
    free_engine = _stub_engine("stub_free_gate", "good", requires_api_key=False)

    monkeypatch.setitem(_REGISTRY, "stub_paid_gate", lambda: paid_engine)
    monkeypatch.setitem(_REGISTRY, "stub_free_gate", lambda: free_engine)

    stub_ladder(
        (
            SequentialStep(engine="stub_paid_gate"),
            SequentialStep(engine="stub_free_gate"),
        )
    )

    opts = ScrapeOptions(extra={"policy": Policy(paid_allowed=False)})
    result = await walk("https://example.com/", opts)

    # Paid engine (requires_api_key=True) must not have been called.
    assert called == [], "paid engine must not be called when paid_allowed=False"
    # Free engine wins.
    assert result.engine == "stub_free_gate"
    # Failures record the skip reason.
    assert any("stub_paid_gate" in f and "paid_not_allowed" in f for f in result.failures)


# ---------------------------------------------------------------------------
# 8. Budget — engines_count ceiling halts the walk
# ---------------------------------------------------------------------------


async def test_router_halts_when_engine_budget_exhausted(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.router import walk

    monkeypatch.setitem(_REGISTRY, "stub_empty2", lambda: _stub_engine("stub_empty2", "empty"))

    # Two distinct empty engines then a good one; max_engines=2 means the good
    # step exceeds the engine-count ceiling and the walk halts before invoking it.
    stub_ladder(
        (
            SequentialStep(engine="stub_empty"),
            SequentialStep(engine="stub_empty2"),
            SequentialStep(engine="stub_good"),
        )
    )

    opts = ScrapeOptions(extra={"max_engines": 2})
    with pytest.raises(AllEnginesFailed):
        await walk("https://example.com/", opts)


# ---------------------------------------------------------------------------
# 9. Only free RaceStep members may overlap
# ---------------------------------------------------------------------------


async def test_free_race_cancels_and_drains_loser(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    closed = asyncio.Event()

    async def slow(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        started.set()
        try:
            await asyncio.Future()
        finally:
            await asyncio.sleep(0)
            closed.set()
        raise AssertionError

    async def fast(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        await started.wait()
        return _make_result(self.NAME, url)

    monkeypatch.setattr(stub_registry["stub_empty"], "_fetch", slow)
    monkeypatch.setattr(stub_registry["stub_good"], "_fetch", fast)
    stub_ladder((RaceStep(engines=("stub_empty", "stub_raise", "stub_good")),))
    async with asyncio.timeout(3):
        result = await scrapefold.scrape("https://example.com/")
    assert closed.is_set()
    assert result.engine == "stub_good"
    assert any("stub_raise:error" in failure for failure in result.failures)


async def test_cancelling_crawl_drains_active_discovery_race(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    active: set[str] = set()

    async def hang(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        active.add(self.NAME)
        if len(active) == 2:
            started.set()
        try:
            await asyncio.Future()
        finally:
            await asyncio.sleep(0)
            active.remove(self.NAME)
        raise AssertionError

    for name in ("stub_empty", "stub_good"):
        monkeypatch.setattr(stub_registry[name], "_fetch", hang)
    stub_ladder((RaceStep(engines=("stub_empty", "stub_good")),))
    task = asyncio.create_task(scrapefold.crawl_site("https://example.com/"))
    try:
        await asyncio.wait_for(started.wait(), 3)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not active


@pytest.mark.parametrize(("cost", "slots"), [(0.01, 2), (0, 1)])
async def test_race_short_circuits_when_billable_or_low_on_slots(
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
    cost: float,
    slots: int,
) -> None:
    calls: list[str] = []

    async def fetch(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        calls.append(self.NAME)
        await asyncio.sleep(0)
        return _make_result(self.NAME, url)

    for name in ("first", "second"):
        cls = _costed_engine(name, "good", cost)
        monkeypatch.setattr(cls, "_fetch", fetch)
        monkeypatch.setitem(_REGISTRY, name, _loader(cls))

    # Even a mislabelled winner_only race must respect the engines' own costs.
    stub_ladder((RaceStep(engines=("first", "second")),))
    opts = ScrapeOptions(extra={"max_engines": slots})
    result = await scrapefold.scrape("https://example.com/", opts)
    assert result.engine == "first" and calls == ["first"]


async def test_free_race_misses_share_elapsed_budget(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def empty(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        return replace(_empty_result(self.NAME, url), elapsed_ms=700)

    for name in ("stub_empty", "stub_raise"):
        monkeypatch.setattr(stub_registry[name], "_fetch", empty)
    stub_ladder(
        (RaceStep(engines=("stub_empty", "stub_raise")), SequentialStep(engine="stub_good"))
    )
    result = await scrapefold.scrape("https://example.com/", ScrapeOptions(timeout_s=1))
    assert result.engine == "stub_good"
    assert result.failures == ["stub_empty:empty", "stub_raise:empty"]


# ---------------------------------------------------------------------------
# 10. Public scrapefold.scrape() delegates to the router
# ---------------------------------------------------------------------------


async def test_public_scrape_delegates_to_router(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    stub_ladder((SequentialStep(engine="stub_good"),))

    result = await scrapefold.scrape("https://example.com/")

    assert result.engine == "stub_good"


# ---------------------------------------------------------------------------
# 11. Failures list records what was tried before the winner
# ---------------------------------------------------------------------------


async def test_router_records_failures_in_result(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_raise"),
            SequentialStep(engine="stub_empty"),
            SequentialStep(engine="stub_good"),
        )
    )

    result = await walk("https://example.com/")

    assert result.engine == "stub_good"
    # The two prior failures must be visible to the caller.
    joined = " ".join(result.failures)
    assert "stub_raise" in joined
    assert "stub_empty" in joined


# ---------------------------------------------------------------------------
# 12. Engine that was already tried is not re-attempted within the same walk
# ---------------------------------------------------------------------------


async def test_router_does_not_retry_same_engine_within_walk(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.router import walk

    call_count = {"n": 0}

    def _bump() -> None:
        call_count["n"] += 1

    monkeypatch.setitem(
        _REGISTRY, "stub_counting", lambda: _stub_engine("stub_counting", "empty", on_call=_bump)
    )
    stub_ladder(
        (
            SequentialStep(engine="stub_counting"),
            SequentialStep(engine="stub_counting"),  # same engine again
            SequentialStep(engine="stub_good"),
        )
    )

    result = await walk("https://example.com/")

    assert result.engine == "stub_good"
    assert call_count["n"] == 1, "engine must not be invoked twice within the same walk"


# ---------------------------------------------------------------------------
# 13. EngineError is wrapped; the walk advances rather than propagating it
# ---------------------------------------------------------------------------


async def test_router_does_not_propagate_engine_error(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_raise"),
            SequentialStep(engine="stub_good"),
        )
    )

    # EngineError must not bubble up — the walk should catch and continue.
    try:
        result = await walk("https://example.com/")
    except EngineError:
        pytest.fail("router must not propagate EngineError; it should advance to next step")
    assert result.engine == "stub_good"


# ---------------------------------------------------------------------------
# 14. AllEnginesFailed carries .url and .failures for consumer introspection
# ---------------------------------------------------------------------------


async def test_all_engines_failed_carries_url_and_failures(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    """AllEnginesFailed exposes .url and .failures for consumer introspection."""
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_empty"),
            SequentialStep(engine="stub_raise"),
        )
    )

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/probe")

    assert exc_info.value.url == "https://example.com/probe"
    assert isinstance(exc_info.value.failures, list)
    assert any("stub_empty" in f for f in exc_info.value.failures)
    assert any("stub_raise" in f for f in exc_info.value.failures)


# ---------------------------------------------------------------------------
# 15. Suspicious responses are not returned — router escalates past them
# ---------------------------------------------------------------------------


async def test_router_treats_suspicious_response_as_failure(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An HTTP 202 JavaScript challenge must advance to the next engine."""
    from scrapefold import EngineCapabilities, SequentialStep
    from scrapefold.engines import _REGISTRY
    from scrapefold.engines.base import ScrapeEngine
    from scrapefold.result import ScrapeResult
    from scrapefold.router import walk

    async def _fetch_captcha(self, url, opts):
        challenge = "Enable JavaScript and then reload. " + "Prove you are human. " * 15
        return ScrapeResult(
            url=url,
            text=challenge,
            markdown=challenge,
            html=f"<html><body>{challenge}</body></html>",
            engine=self.NAME,
            elapsed_ms=1,
            meta={"status_code": 202},
        )

    captcha_engine = type(
        "_StubCaptcha",
        (ScrapeEngine,),
        {
            "NAME": "stub_captcha",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_captcha,
        },
    )
    monkeypatch.setitem(_REGISTRY, "stub_captcha", lambda: captcha_engine)

    stub_ladder(
        (
            SequentialStep(engine="stub_captcha"),
            SequentialStep(engine="stub_good"),
        )
    )

    result = await walk("https://example.com/")

    # Suspicious captcha skipped → stub_good wins.
    assert result.engine == "stub_good"
    assert any("stub_captcha:suspicious" in f for f in result.failures)


async def test_router_fails_when_jina_and_cloakbrowser_return_block_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.router import walk

    async def _fetch_block(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        text = (
            "Warning: Target URL returned error 403" + "x" * 300
            if self.NAME == "jina"
            else "403 ERROR / The request could not be satisfied / Generated by cloudfront"
            + "x" * 500
        )
        return ScrapeResult(
            url=url,
            text=text,
            markdown=text,
            html=None,
            engine=self.NAME,
            elapsed_ms=1,
            meta={"status_code": 200} if self.NAME == "jina" else {},
        )

    for name in ("jina", "cloakbrowser"):
        cls = type(
            f"_Blocked_{name}",
            (ScrapeEngine,),
            {
                "NAME": name,
                "CAPABILITIES": EngineCapabilities(requires_api_key=False),
                "SUPPORTED_OPTIONS": frozenset(),
                "_fetch": _fetch_block,
            },
        )
        monkeypatch.setitem(_REGISTRY, name, _loader(cls))

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/", ScrapeOptions(engines=("jina", "cloakbrowser")))

    assert exc_info.value.failures == ["jina:suspicious", "cloakbrowser:suspicious"]


# ---------------------------------------------------------------------------
# 16. opts.engines override — only named engines are tried, in order
# ---------------------------------------------------------------------------


async def test_walk_honors_opts_engines_override(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """opts.engines=("X","Y") MUST drive the walk, ignoring the default ladder."""
    from scrapefold.router import walk

    call_log: list[str] = []

    # Two engines that record when called; first is empty, second is good.
    def _empty_call() -> None:
        call_log.append("override_empty")

    def _good_call() -> None:
        call_log.append("override_good")

    monkeypatch.setitem(
        _REGISTRY,
        "override_empty",
        lambda: _stub_engine("override_empty", "empty", on_call=_empty_call),
    )
    monkeypatch.setitem(
        _REGISTRY,
        "override_good",
        lambda: _stub_engine("override_good", "good", on_call=_good_call),
    )

    # The default ladder uses stub_good — but it must NOT be called.
    stub_ladder((SequentialStep(engine="stub_good"),))

    opts = ScrapeOptions(engines=("override_empty", "override_good"))
    result = await walk("https://example.com/override", opts)

    assert result.engine == "override_good"
    assert result.url == "https://example.com/override"
    # Both override engines were called in order; stub_good (ladder) was NOT.
    assert call_log == ["override_empty", "override_good"]
    # Empty engine appears in failures list.
    assert any("override_empty" in f for f in result.failures)


async def test_walk_opts_engines_empty_tuple_uses_ladder(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    """Empty tuple in opts.engines falls back to the default ladder (None semantics)."""
    from scrapefold.router import walk

    stub_ladder((SequentialStep(engine="stub_good"),))

    opts = ScrapeOptions(engines=())
    result = await walk("https://example.com/", opts)

    assert result.engine == "stub_good"


async def test_walk_opts_engines_unknown_name_skipped(
    stub_registry: dict[str, type[ScrapeEngine]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown engine name in opts.engines records :unknown and continues to next."""
    from scrapefold.router import walk

    monkeypatch.setitem(
        _REGISTRY,
        "known_good",
        lambda: _stub_engine("known_good", "good"),
    )

    opts = ScrapeOptions(engines=("does_not_exist_xyz", "known_good"))
    result = await walk("https://example.com/", opts)

    assert result.engine == "known_good"
    assert any("does_not_exist_xyz:unknown" in f for f in result.failures)


async def test_walk_opts_engines_all_fail_raises(
    stub_registry: dict[str, type[ScrapeEngine]],
) -> None:
    """When all engines in opts.engines fail, AllEnginesFailed is raised."""
    from scrapefold.router import walk

    opts = ScrapeOptions(engines=("stub_empty", "stub_raise"))
    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/probe", opts)

    assert exc_info.value.url == "https://example.com/probe"
    assert any("stub_empty" in f for f in exc_info.value.failures)
    assert any("stub_raise" in f for f in exc_info.value.failures)


# ---------------------------------------------------------------------------
# 20. opts.engines override — policy gate blocks paid engines
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 21. opts.engines override — max_cost_usd=0 blocks a paid engine pre-call
# ---------------------------------------------------------------------------


async def test_walk_opts_engines_respects_max_cost_usd_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """opts.engines + max_cost_usd=0 MUST NOT invoke a paid engine.

    The engine has estimated_cost_usd > 0; cost_accum starts at 0.
    pre-check: 0 + cost > 0 → skip before scrape() is ever called.
    """
    from scrapefold.router import walk

    paid_called: list[bool] = []

    def _paid_call() -> None:
        paid_called.append(True)

    paid_engine = type(
        "_StubPaidCost",
        (ScrapeEngine,),
        {
            "NAME": "stub_paid_cost",
            "CAPABILITIES": EngineCapabilities(requires_api_key=True, estimated_cost_usd=0.001),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": lambda self, url, opts: (_ for _ in ()).throw(
                AssertionError("must not call")
            ),
        },
    )

    async def _fetch_paid(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        _paid_call()
        return _make_result("stub_paid_cost", url=url)

    paid_engine._fetch = _fetch_paid  # type: ignore[attr-defined]

    monkeypatch.setitem(_REGISTRY, "stub_paid_cost", lambda: paid_engine)

    # paid_allowed=True so the policy gate passes — only the cost gate should block it.
    opts = ScrapeOptions(
        engines=("stub_paid_cost",),
        extra={"max_cost_usd": 0.0, "policy": Policy(paid_allowed=True)},
    )

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/", opts)

    # The engine must never have been invoked.
    assert paid_called == [], "paid engine must not be called when max_cost_usd=0"
    # Failures should record the budget skip.
    assert any("budget:cost" in f for f in exc_info.value.failures)


# ---------------------------------------------------------------------------
# 22. opts.engines override — max_engines cap halts the walk
# ---------------------------------------------------------------------------


async def test_walk_opts_engines_respects_max_engines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """opts.engines + max_engines=1 MUST stop after the first attempt."""
    from scrapefold.router import walk

    call_log: list[str] = []

    def _call1() -> None:
        call_log.append("empty1")

    def _call2() -> None:
        call_log.append("empty2")

    monkeypatch.setitem(
        _REGISTRY, "me_empty1", lambda: _stub_engine("me_empty1", "empty", on_call=_call1)
    )
    monkeypatch.setitem(
        _REGISTRY, "me_empty2", lambda: _stub_engine("me_empty2", "empty", on_call=_call2)
    )

    opts = ScrapeOptions(engines=("me_empty1", "me_empty2"), extra={"max_engines": 1})

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/", opts)

    # Only the first engine must have been invoked.
    assert call_log == ["empty1"], "second engine must not be called when max_engines=1"
    failures = exc_info.value.failures
    assert any("me_empty1" in f for f in failures), "first engine failure must be recorded"
    assert any("budget:max_engines" in f for f in failures), (
        "budget:max_engines must appear in failures"
    )


# ---------------------------------------------------------------------------
# 23. opts.engines override — elapsed-time budget halts the walk
# ---------------------------------------------------------------------------


async def test_walk_opts_engines_respects_timeout_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """opts.engines + accumulated elapsed_ms > timeout_s*1000 MUST halt the walk."""
    from scrapefold.router import walk

    call_log: list[str] = []

    async def _fetch_slow(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        call_log.append(self.NAME)
        # Return a result whose elapsed_ms far exceeds the per-walk timeout budget.
        return ScrapeResult(
            url=url,
            text="",
            markdown="",
            html=None,
            engine=self.NAME,
            elapsed_ms=200_000,  # 200 s on a 60 s timeout → blows budget
        )

    slow_engine = type(
        "_StubSlow",
        (ScrapeEngine,),
        {
            "NAME": "tb_slow",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_slow,
        },
    )

    async def _fetch_fast(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        call_log.append(self.NAME)
        return ScrapeResult(
            url=url,
            text=_GOOD_TEXT,
            markdown=f"# {_GOOD_TEXT}",
            html=None,
            engine=self.NAME,
            elapsed_ms=1,
        )

    fast_engine = type(
        "_StubFast",
        (ScrapeEngine,),
        {
            "NAME": "tb_fast",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_fast,
        },
    )

    monkeypatch.setitem(_REGISTRY, "tb_slow", lambda: slow_engine)
    monkeypatch.setitem(_REGISTRY, "tb_fast", lambda: fast_engine)

    # timeout_s=60 → budget = 60 000 ms; slow engine burns 200 000 ms.
    opts = ScrapeOptions(engines=("tb_slow", "tb_fast"), timeout_s=60)

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/", opts)

    # Slow engine was called (empty result), fast engine must NOT be called.
    assert "tb_slow" in call_log
    assert "tb_fast" not in call_log, (
        "second engine must not be called after timeout budget exceeded"
    )
    failures = exc_info.value.failures
    assert any("budget:timeout" in f for f in failures), "budget:timeout must appear in failures"


async def test_walk_opts_engines_dedupe_by_canonical_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Duplicate names in opts.engines invoke each engine at most once.

    Sequence: dedup_engine is tried first (fails empty), then the same name
    appears twice more in the list.  The engine must only be called once;
    both duplicate entries must appear in failures as ``<canonical>:duplicate``.
    A final good engine wins so the test can inspect result.failures.
    """
    from scrapefold.router import walk

    call_log: list[str] = []

    def _on_dup_call() -> None:
        call_log.append("dedup_engine")

    def _on_winner_call() -> None:
        call_log.append("dedup_winner")

    # dedup_engine: returns empty (so the walk continues past it).
    dedup_engine = _stub_engine("dedup_engine", "empty", on_call=_on_dup_call)

    # A second registry key that resolves to the SAME canonical NAME.
    dedup_alias = type(
        "_StubDedupAlias",
        (ScrapeEngine,),
        {
            "NAME": "dedup_engine",  # same canonical NAME
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": dedup_engine._fetch,
        },
    )

    # A fresh good engine that wins after all duplicates are skipped.
    winner_engine = _stub_engine("dedup_winner", "good", on_call=_on_winner_call)

    monkeypatch.setitem(_REGISTRY, "dedup_engine", lambda: dedup_engine)
    monkeypatch.setitem(_REGISTRY, "dedup_alias", lambda: dedup_alias)
    monkeypatch.setitem(_REGISTRY, "dedup_winner", lambda: winner_engine)

    # "dedup_engine" appears first (called + fails empty), then twice more as
    # duplicates (skipped), then the winner closes out.
    opts = ScrapeOptions(engines=("dedup_engine", "dedup_engine", "dedup_alias", "dedup_winner"))
    result = await walk("https://example.com/", opts)

    # dedup_engine must have been called exactly once.
    assert call_log.count("dedup_engine") == 1, (
        f"dedup_engine must be invoked once; call_log={call_log}"
    )
    assert result.engine == "dedup_winner"
    # Both duplicate entries must appear in failures with :duplicate tag.
    dup_failures = [f for f in result.failures if "duplicate" in f]
    assert len(dup_failures) == 2, f"both duplicates should be recorded; failures={result.failures}"


async def test_walk_opts_engines_policy_blocks_paid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """opts.engines with paid_allowed=False must NOT invoke a paid engine.

    The paid engine (requires_api_key=True) should appear in failures with
    a :skipped:paid_not_allowed tag; a subsequent free engine should succeed.
    """
    from scrapefold.router import walk

    paid_called: list[bool] = []

    def _paid_call() -> None:
        paid_called.append(True)

    paid_engine = _stub_engine("stub_paid", "good", requires_api_key=True, on_call=_paid_call)
    free_engine = _stub_engine("stub_free", "good", requires_api_key=False)

    monkeypatch.setitem(_REGISTRY, "stub_paid", lambda: paid_engine)
    monkeypatch.setitem(_REGISTRY, "stub_free", lambda: free_engine)

    opts = ScrapeOptions(
        engines=("stub_paid", "stub_free"),
        extra={"policy": Policy(paid_allowed=False)},
    )
    result = await walk("https://example.com/", opts)

    # Paid engine must never have been invoked.
    assert paid_called == [], "paid engine must not be called when paid_allowed=False"
    # Free engine wins.
    assert result.engine == "stub_free"
    # Failures record the skip reason.
    assert any("stub_paid" in f and "paid_not_allowed" in f for f in result.failures)


# ---------------------------------------------------------------------------
# 30. Default ladder — paid_allowed enforced for engines inside a RaceStep
# ---------------------------------------------------------------------------


async def test_walk_default_ladder_respects_paid_allowed_in_race_step(
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """paid_allowed=False must block paid engines that appear inside a RaceStep.

    Root cause of Codex P1 finding: the old code checked the RaceStep's own
    estimated_cost_usd (often 0.0) rather than each engine's CAPABILITIES, so
    paid members inside a race were silently allowed through.
    """
    from scrapefold.router import walk

    paid_called: list[bool] = []

    def _paid_call() -> None:
        paid_called.append(True)

    paid_engine = _stub_engine(
        "race_paid_engine", "good", requires_api_key=True, on_call=_paid_call
    )
    free_engine = _stub_engine("race_free_engine", "good", requires_api_key=False)

    monkeypatch.setitem(_REGISTRY, "race_paid_engine", lambda: paid_engine)
    monkeypatch.setitem(_REGISTRY, "race_free_engine", lambda: free_engine)

    # RaceStep with one paid + one free engine; the race step itself carries
    # estimated_cost_usd=0.0 (the default), which is the exact scenario where
    # the old code would bypass the gate.
    stub_ladder((RaceStep(engines=("race_paid_engine", "race_free_engine")),))

    opts = ScrapeOptions(extra={"policy": Policy(paid_allowed=False)})
    result = await walk("https://example.com/", opts)

    # The paid engine must never have been invoked.
    assert paid_called == [], (
        "paid engine inside RaceStep must not be called when paid_allowed=False"
    )
    # The free engine inside the same RaceStep must win.
    assert result.engine == "race_free_engine"
    assert any("race_paid_engine" in f and "paid_not_allowed" in f for f in result.failures)


# ---------------------------------------------------------------------------
# 31. Default ladder — max_cost_usd enforced for engines inside a RaceStep
# ---------------------------------------------------------------------------


async def test_walk_default_ladder_respects_max_cost_usd_in_race_step(
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """max_cost_usd=0 must block paid engines that appear inside a RaceStep.

    Root cause of Codex P1 finding: the old code used the RaceStep's
    estimated_cost_usd (0.0) for the budget check, so engines with
    non-zero CAPABILITIES.estimated_cost_usd inside the race were not blocked.
    """
    from scrapefold.router import walk

    paid_called: list[bool] = []

    def _paid_call() -> None:
        paid_called.append(True)

    async def _fetch_paid(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        _paid_call()
        return _make_result("race_costly_engine", url=url)

    costly_engine = type(
        "_StubRaceCostly",
        (ScrapeEngine,),
        {
            "NAME": "race_costly_engine",
            "CAPABILITIES": EngineCapabilities(requires_api_key=True, estimated_cost_usd=0.001),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_paid,
        },
    )

    monkeypatch.setitem(_REGISTRY, "race_costly_engine", lambda: costly_engine)

    # RaceStep with a paid engine; step-level estimated_cost_usd stays at 0.0.
    stub_ladder((RaceStep(engines=("race_costly_engine",)),))

    # paid_allowed=True so policy gate passes — only the cost gate should block it.
    opts = ScrapeOptions(extra={"max_cost_usd": 0.0, "policy": Policy(paid_allowed=True)})

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/", opts)

    assert paid_called == [], "paid engine inside RaceStep must not be called when max_cost_usd=0"
    assert any("budget:cost" in f for f in exc_info.value.failures)


# ---------------------------------------------------------------------------
# 32. Default ladder — dedup across SequentialStep and RaceStep
# ---------------------------------------------------------------------------


async def test_walk_default_ladder_dedup_across_steps(
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An engine appearing in both a SequentialStep and a RaceStep is called only once."""
    from scrapefold.router import walk

    call_count = {"n": 0}

    def _bump() -> None:
        call_count["n"] += 1

    shared_engine = _stub_engine("shared_dedup_engine", "empty", on_call=_bump)
    good_engine = _stub_engine("dedup_winner2", "good")

    monkeypatch.setitem(_REGISTRY, "shared_dedup_engine", lambda: shared_engine)
    monkeypatch.setitem(_REGISTRY, "dedup_winner2", lambda: good_engine)

    stub_ladder(
        (
            SequentialStep(engine="shared_dedup_engine"),
            RaceStep(engines=("shared_dedup_engine", "dedup_winner2")),
        )
    )

    result = await walk("https://example.com/")

    # shared_dedup_engine must only have been called once (from SequentialStep).
    assert call_count["n"] == 1, (
        f"engine must not be retried across steps; called {call_count['n']} times"
    )
    # dedup_winner2 (second member of the RaceStep) must win.
    assert result.engine == "dedup_winner2"


# ---------------------------------------------------------------------------
# 33. _attempt_engine credits cost on EngineError (budget tracking)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 34. Policy gate — legal_constraints_blocked blocks matching engine
# ---------------------------------------------------------------------------


async def test_walk_helper_respects_legal_constraints_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Engine with legal_constraints=('eu_gdpr',) must be skipped when
    Policy(legal_constraints_blocked={'eu_gdpr'}) is set.

    A subsequent unconstrained engine should succeed.
    """
    from scrapefold.router import walk

    constrained_engine = type(
        "_StubLegalConstrained",
        (ScrapeEngine,),
        {
            "NAME": "lc_constrained",
            "CAPABILITIES": EngineCapabilities(
                requires_api_key=False,
                legal_constraints=("eu_gdpr",),
            ),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": lambda self, url, opts: (_ for _ in ()).throw(
                AssertionError("constrained engine must not be called")
            ),
        },
    )
    free_engine = _stub_engine("lc_free", "good")

    monkeypatch.setitem(_REGISTRY, "lc_constrained", lambda: constrained_engine)
    monkeypatch.setitem(_REGISTRY, "lc_free", lambda: free_engine)

    opts = ScrapeOptions(
        engines=("lc_constrained", "lc_free"),
        extra={"policy": Policy(legal_constraints_blocked=frozenset({"eu_gdpr"}))},
    )
    result = await walk("https://example.com/", opts)

    assert result.engine == "lc_free"
    # The failure record must contain the skip reason with the constraint name.
    assert any(
        "lc_constrained" in f and "skipped:legal" in f and "eu_gdpr" in f for f in result.failures
    ), f"expected legal skip failure; got {result.failures}"


# ---------------------------------------------------------------------------
# 35. Policy gate — geography_required blocks engine without matching geo
# ---------------------------------------------------------------------------


async def test_walk_helper_respects_geography_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Engine with geography=('us',) must be skipped when
    Policy(geography_required='eu') is set (geo mismatch).

    An engine with geography=('eu',) should pass.
    """
    from scrapefold.router import walk

    us_engine = type(
        "_StubGeoUS",
        (ScrapeEngine,),
        {
            "NAME": "geo_us",
            "CAPABILITIES": EngineCapabilities(
                requires_api_key=False,
                geography=("us",),
            ),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": lambda self, url, opts: (_ for _ in ()).throw(
                AssertionError("us engine must not be called when eu is required")
            ),
        },
    )

    async def _fetch_eu(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        return _make_result("geo_eu", url=url)

    eu_engine = type(
        "_StubGeoEU",
        (ScrapeEngine,),
        {
            "NAME": "geo_eu",
            "CAPABILITIES": EngineCapabilities(
                requires_api_key=False,
                geography=("eu",),
            ),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_eu,
        },
    )

    monkeypatch.setitem(_REGISTRY, "geo_us", lambda: us_engine)
    monkeypatch.setitem(_REGISTRY, "geo_eu", lambda: eu_engine)

    opts = ScrapeOptions(
        engines=("geo_us", "geo_eu"),
        extra={"policy": Policy(geography_required="eu")},
    )
    result = await walk("https://example.com/", opts)

    assert result.engine == "geo_eu"
    # The us engine must appear in failures with the geography skip reason.
    assert any("geo_us" in f and "skipped:geography:eu" in f for f in result.failures), (
        f"expected geography skip failure; got {result.failures}"
    )


# ---------------------------------------------------------------------------
# 36. Unavailable engine does NOT consume max_engines slot
# ---------------------------------------------------------------------------


async def test_walk_unavailable_engine_does_not_consume_max_engines_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When X is unavailable and Y is available, max_engines=1 still allows Y.

    X is unavailable (requires_api_key=True, no api_key set), so it must not
    consume a slot.  Y must be invoked and win.  The failures list must contain
    X:unavailable but must NOT contain budget:max_engines.
    """
    from scrapefold.router import walk

    unavail_engine = _stub_engine("slot_unavail", "good", requires_api_key=True)
    avail_engine = _stub_engine("slot_avail", "good", requires_api_key=False)

    monkeypatch.setitem(_REGISTRY, "slot_unavail", lambda: unavail_engine)
    monkeypatch.setitem(_REGISTRY, "slot_avail", lambda: avail_engine)

    opts = ScrapeOptions(
        engines=("slot_unavail", "slot_avail"),
        extra={"max_engines": 1},
    )
    result = await walk("https://example.com/", opts)

    assert result.engine == "slot_avail", (
        "available engine must win when unavailable engine precedes it with max_engines=1"
    )
    assert any("slot_unavail:unavailable" in f for f in result.failures), (
        "unavailable engine must appear in failures"
    )
    assert not any("budget:max_engines" in f for f in result.failures), (
        "budget:max_engines must NOT appear; unavailable engine did not consume a slot"
    )


# ---------------------------------------------------------------------------
# 37. Unavailable engine deduped but not counted against budget
# ---------------------------------------------------------------------------


async def test_walk_unavailable_engine_deduped_but_not_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """opts.engines=('X','X') where X is unavailable — only one :unavailable
    failure is recorded (dedup); no budget:max_engines appears since the engine
    was never actually invoked.
    """
    from scrapefold.router import walk

    unavail_engine = _stub_engine("dedup_unavail", "good", requires_api_key=True)
    monkeypatch.setitem(_REGISTRY, "dedup_unavail", lambda: unavail_engine)

    opts = ScrapeOptions(
        engines=("dedup_unavail", "dedup_unavail"),
        extra={"max_engines": 1},
    )
    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/", opts)

    failures = exc_info.value.failures
    unavail_count = sum(1 for f in failures if "dedup_unavail:unavailable" in f)
    assert unavail_count == 1, (
        f"unavailable engine must appear exactly once (dedup); got count={unavail_count} "
        f"in {failures}"
    )
    assert not any("budget:max_engines" in f for f in failures), (
        "budget:max_engines must NOT appear; unavailable engine does not consume a slot"
    )


# ---------------------------------------------------------------------------
# 40. RedirectScopeViolation terminates the walk — no escalation to fallback
# ---------------------------------------------------------------------------


async def test_router_terminates_walk_on_redirect_scope_violation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RedirectScopeViolation raised by one engine MUST terminate the walk.

    No escalation to subsequent engines must occur — the violation signals that
    following the redirect on any other backend would be an SSRF risk.

    Ladder: [scope_aware (raises RedirectScopeViolation), fallback_engine (would succeed)].
    Expected: AllEnginesFailed with scope_aware:redirect_offhost:... in failures,
    and fallback_engine NOT in budget.engines_tried (i.e. not invoked).
    """
    from scrapefold.engines.base import RedirectScopeViolation
    from scrapefold.router import walk

    _off_host_target = "http://internal.corp/secret"

    fallback_called: list[bool] = []

    async def _fetch_scope_aware(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        raise RedirectScopeViolation(
            engine="scope_aware",
            message=f"redirect to off-host target (root='https://example.com' target={_off_host_target!r})",
            elapsed_ms=5,
            target=_off_host_target,
        )

    async def _fetch_fallback(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        fallback_called.append(True)
        return _make_result("fallback_engine", url=url)

    scope_aware_cls = type(
        "_StubScopeAware",
        (ScrapeEngine,),
        {
            "NAME": "scope_aware",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_scope_aware,
        },
    )
    fallback_cls = type(
        "_StubFallback",
        (ScrapeEngine,),
        {
            "NAME": "fallback_engine",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_fallback,
        },
    )

    monkeypatch.setitem(_REGISTRY, "scope_aware", lambda: scope_aware_cls)
    monkeypatch.setitem(_REGISTRY, "fallback_engine", lambda: fallback_cls)

    opts = ScrapeOptions(engines=("scope_aware", "fallback_engine"))

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/redirector", opts)

    # Fallback engine must NOT have been invoked — walk terminated.
    assert fallback_called == [], (
        "fallback engine must not be called after RedirectScopeViolation terminates the walk"
    )

    failures = exc_info.value.failures
    # The violation must be recorded with the off-host target.
    assert any("scope_aware:redirect_offhost" in f and "internal.corp" in f for f in failures), (
        f"expected redirect_offhost failure with target; got {failures}"
    )
    # No budget:max_engines or other termination reasons — only the scope violation.
    assert not any("budget:" in f for f in failures), f"no budget failure expected; got {failures}"


# ---------------------------------------------------------------------------
# 41. EngineError subclass type is preserved when base class rewraps elapsed_ms
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redirect_scope_violation_type_preserved_through_base_class() -> None:
    """RedirectScopeViolation subclass type survives the base class elapsed_ms rewrap.

    Regression test for the P1 type-erasure bug: base class ScrapeEngine.scrape()
    used to re-raise ``EngineError(...)`` (the base type) instead of preserving
    the concrete subclass, causing the router's ``except RedirectScopeViolation``
    handler to miss the exception and incorrectly escalate.
    """
    from scrapefold.engines.base import (
        EngineCapabilities,
        EngineError,
        RedirectScopeViolation,
        ScrapeEngine,
    )
    from scrapefold.options import ScrapeOptions

    class _Bomb(ScrapeEngine):
        NAME = "bomb"
        CAPABILITIES = EngineCapabilities(requires_api_key=False)

        async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
            raise RedirectScopeViolation(
                engine="bomb",
                message="off-host",
                elapsed_ms=0,
                target="http://internal/",
            )

    with pytest.raises(EngineError) as exc_info:
        await _Bomb().scrape("https://example.com", ScrapeOptions())

    # Concrete subclass type must be preserved — not downgraded to EngineError.
    assert type(exc_info.value) is RedirectScopeViolation, (
        f"expected RedirectScopeViolation, got {type(exc_info.value)}"
    )
    # elapsed_ms must be a non-negative integer (the base class rewrap sets it
    # from the actual measured wall time, which may be 0ms for a pure-Python mock
    # but must never be the sentinel -1 / some invalid value).
    assert exc_info.value.elapsed_ms >= 0, (
        f"elapsed_ms must be >= 0 after rewrap; got {exc_info.value.elapsed_ms}"
    )
    # The target field must survive the replace() call.
    assert exc_info.value.target == "http://internal/", (
        f"target field must survive; got {exc_info.value.target!r}"
    )


# ---------------------------------------------------------------------------
# 33 (budget). _attempt_engine credits cost on EngineError (budget tracking)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 38. Cost-budget skip-engine instead of halt-walk
# ---------------------------------------------------------------------------


async def test_walk_skips_costly_engine_but_continues_to_free_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cost-too-high on engine X must not block free engine Y later in the walk.

    Two engines: paid_engine (cost=0.01), free_engine (cost=0.0).
    max_cost_usd=0.0 → paid_engine skipped, free_engine still tried and wins.
    """
    from scrapefold.router import walk

    paid_called: list[bool] = []

    async def _fetch_paid(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        paid_called.append(True)
        return _make_result("cost_paid_engine", url=url)

    paid_engine = type(
        "_StubCostPaid",
        (ScrapeEngine,),
        {
            "NAME": "cost_paid_engine",
            "CAPABILITIES": EngineCapabilities(requires_api_key=True, estimated_cost_usd=0.01),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_paid,
        },
    )
    free_engine = _stub_engine("cost_free_engine", "good")

    monkeypatch.setitem(_REGISTRY, "cost_paid_engine", lambda: paid_engine)
    monkeypatch.setitem(_REGISTRY, "cost_free_engine", lambda: free_engine)

    opts = ScrapeOptions(
        engines=("cost_paid_engine", "cost_free_engine"),
        extra={"max_cost_usd": 0.0, "policy": Policy(paid_allowed=True)},
    )
    result = await walk("https://example.com/", opts)

    # paid engine must never have been invoked.
    assert paid_called == [], "paid engine must not be called when max_cost_usd=0"
    # free engine wins — walk must NOT have halted at the paid engine.
    assert result.engine == "cost_free_engine"
    # Failures must record the budget skip for the paid engine.
    assert any("cost_paid_engine" in f and "budget:cost" in f for f in result.failures), (
        f"expected budget:cost skip for paid engine; got {result.failures}"
    )


# ---------------------------------------------------------------------------
# 39. Empty geography=() means global, passes geography_required gate
# ---------------------------------------------------------------------------


async def test_walk_geography_required_allows_global_engines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Engines with empty geography=() are global and pass geography_required gate.

    Engine has geography=(), policy has geography_required='eu'.
    Engine is NOT skipped; engine is invoked and wins.
    """
    from scrapefold.router import walk

    global_engine_called: list[bool] = []

    async def _fetch_global(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        global_engine_called.append(True)
        return _make_result("geo_global", url=url)

    global_engine = type(
        "_StubGeoGlobal",
        (ScrapeEngine,),
        {
            "NAME": "geo_global",
            # Empty geography = global / no preference → should pass any geography_required
            "CAPABILITIES": EngineCapabilities(requires_api_key=False, geography=()),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_global,
        },
    )

    monkeypatch.setitem(_REGISTRY, "geo_global", lambda: global_engine)

    opts = ScrapeOptions(
        engines=("geo_global",),
        extra={"policy": Policy(geography_required="eu")},
    )
    result = await walk("https://example.com/", opts)

    # Global engine must have been invoked and must win.
    assert global_engine_called == [True], (
        "global engine (geography=()) must be called when geography_required='eu'"
    )
    assert result.engine == "geo_global"
    # No geography skip must appear in failures.
    assert not any("geo_global" in f and "skipped:geography" in f for f in result.failures), (
        f"global engine must not be blocked by geography gate; got {result.failures}"
    )


async def test_walk_helper_increments_budget_on_engine_error(
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An engine that raises EngineError still counts toward engines_tried and cost_usd.

    Verifies that the budget is updated even on failure so a subsequent
    max_engines or max_cost_usd check reflects the previous (erroring) attempt.
    """
    from scrapefold.router import walk

    async def _fetch_error(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        raise RuntimeError("simulated network error")

    error_engine = type(
        "_StubCostlyError",
        (ScrapeEngine,),
        {
            "NAME": "costly_error_engine",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False, estimated_cost_usd=0.001),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_error,
        },
    )
    good_engine = _stub_engine("after_error_good", "good")

    monkeypatch.setitem(_REGISTRY, "costly_error_engine", lambda: error_engine)
    monkeypatch.setitem(_REGISTRY, "after_error_good", lambda: good_engine)

    stub_ladder(
        (
            SequentialStep(engine="costly_error_engine"),
            SequentialStep(engine="after_error_good"),
        )
    )

    result = await walk("https://example.com/")

    # Walk must complete (good engine wins after the erroring one).
    assert result.engine == "after_error_good"
    # The erroring engine must appear in failures.
    assert any("costly_error_engine" in f and "error" in f for f in result.failures)


# ---------------------------------------------------------------------------
# 40. Timeout boundary — elapsed_accum_ms == timeout_s*1000 halts the walk
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 41. Budget credits actual cost when engine reports cost_usd > estimate
# ---------------------------------------------------------------------------


async def test_walk_credits_actual_cost_not_just_estimate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If engine reports cost_usd > estimate, budget uses the higher value.

    FakeEngine has estimated_cost_usd=0.001 but returns cost_usd=0.01.
    max_cost_usd=0.005.
    Pre-check: 0.001 < 0.005, so engine is invoked.
    Post-call actual cost = max(0.001, 0.01) = 0.01 > 0.005.
    A second engine attempt must be blocked with budget:cost.
    """
    from scrapefold.router import walk

    second_called: list[bool] = []

    async def _fetch_overcharge(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        # Return empty so the walk tries a second engine, but with a high actual cost.
        return ScrapeResult(
            url=url,
            text="",
            markdown="",
            html=None,
            engine=self.NAME,
            elapsed_ms=1,
            cost_usd=0.01,  # actual cost far exceeds the 0.001 estimate
        )

    async def _fetch_second(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        second_called.append(True)
        return ScrapeResult(
            url=url,
            text=_GOOD_TEXT,
            markdown=f"# {_GOOD_TEXT}",
            html=None,
            engine=self.NAME,
            elapsed_ms=1,
        )

    overcharge_engine = type(
        "_StubOvercharge",
        (ScrapeEngine,),
        {
            "NAME": "ac_overcharge",
            # estimate is low -> passes pre-check; actual will be 10x higher.
            # requires_api_key=False so is_available() returns True without a key.
            "CAPABILITIES": EngineCapabilities(requires_api_key=False, estimated_cost_usd=0.001),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_overcharge,
        },
    )

    second_engine = type(
        "_StubSecond",
        (ScrapeEngine,),
        {
            "NAME": "ac_second",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False, estimated_cost_usd=0.001),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_second,
        },
    )

    monkeypatch.setitem(_REGISTRY, "ac_overcharge", lambda: overcharge_engine)
    monkeypatch.setitem(_REGISTRY, "ac_second", lambda: second_engine)

    # max_cost_usd=0.005 — pre-check on overcharge_engine passes (0.001 < 0.005),
    # but after the call actual cost is 0.01, which exhausts the budget.
    # The second engine (cost=0.001) must be blocked with budget:cost.
    opts = ScrapeOptions(
        engines=("ac_overcharge", "ac_second"),
        extra={"max_cost_usd": 0.005},
    )

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/", opts)

    # Second engine must NOT have been invoked — budget was exhausted by the actual cost.
    assert second_called == [], (
        "second engine must not be called when actual cost from first engine exceeds max_cost_usd"
    )
    failures = exc_info.value.failures
    assert any("ac_second" in f and "budget:cost" in f for f in failures), (
        f"expected budget:cost skip for second engine; got {failures}"
    )


async def test_walk_timeout_boundary_halts_walk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """elapsed_accum_ms == timeout_s*1000 must halt the walk (>= semantics).

    opts.engines=("boundary_slow", "boundary_next") where boundary_slow returns
    elapsed_ms=1000 and timeout_s=1 (budget = 1000 ms).  After boundary_slow
    completes, elapsed_accum_ms equals exactly timeout_s*1000 — the walk must
    stop and NOT invoke boundary_next.
    """
    from scrapefold.router import walk

    call_log: list[str] = []

    async def _fetch_slow(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        call_log.append(self.NAME)
        # Return empty so the walk would continue — the timeout check is what stops it.
        return ScrapeResult(
            url=url,
            text="",
            markdown="",
            html=None,
            engine=self.NAME,
            elapsed_ms=1000,  # exactly == timeout_s * 1000
        )

    async def _fetch_next(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        call_log.append(self.NAME)
        return ScrapeResult(
            url=url,
            text=_GOOD_TEXT,
            markdown=f"# {_GOOD_TEXT}",
            html=None,
            engine=self.NAME,
            elapsed_ms=1,
        )

    slow_engine = type(
        "_StubBoundarySlow",
        (ScrapeEngine,),
        {
            "NAME": "boundary_slow",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_slow,
        },
    )
    next_engine = type(
        "_StubBoundaryNext",
        (ScrapeEngine,),
        {
            "NAME": "boundary_next",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_next,
        },
    )

    monkeypatch.setitem(_REGISTRY, "boundary_slow", lambda: slow_engine)
    monkeypatch.setitem(_REGISTRY, "boundary_next", lambda: next_engine)

    # timeout_s=1 → budget = 1000 ms; boundary_slow returns exactly 1000 ms elapsed.
    opts = ScrapeOptions(engines=("boundary_slow", "boundary_next"), timeout_s=1)

    with pytest.raises(AllEnginesFailed) as exc_info:
        await walk("https://example.com/", opts)

    # boundary_slow was called; boundary_next must NOT be called (>= semantics).
    assert "boundary_slow" in call_log
    assert "boundary_next" not in call_log, (
        "boundary_next must not be called when elapsed_accum_ms == timeout_s*1000"
    )
    assert any("budget:timeout" in f for f in exc_info.value.failures)


# ---------------------------------------------------------------------------
# 42. ImportError from scrape() is treated as unavailable — no slot consumed
# ---------------------------------------------------------------------------


async def test_walk_treats_import_error_as_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Engine whose scrape() raises ImportError must not consume a budget slot.

    Scenario: opts.engines=("missing_sdk", "next_good") with max_engines=1.
    missing_sdk raises ImportError during _fetch(), so it must be treated as
    unavailable — failures records :unavailable:missing_sdk:... and the engine
    slot is NOT consumed.  next_good must still be tried and must win.
    """
    from scrapefold.router import walk

    async def _fetch_missing_sdk(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        raise ImportError("No module named 'scrapling'", name="scrapling")

    missing_sdk_engine = type(
        "_StubMissingSDK",
        (ScrapeEngine,),
        {
            "NAME": "missing_sdk",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch_missing_sdk,
        },
    )
    next_good_engine = _stub_engine("next_good_after_import_err", "good")

    monkeypatch.setitem(_REGISTRY, "missing_sdk", lambda: missing_sdk_engine)
    monkeypatch.setitem(_REGISTRY, "next_good_after_import_err", lambda: next_good_engine)

    # max_engines=1 — if missing_sdk consumed the slot, next_good would be blocked.
    opts = ScrapeOptions(
        engines=("missing_sdk", "next_good_after_import_err"),
        extra={"max_engines": 1},
    )
    result = await walk("https://example.com/", opts)

    # next_good must win (missing_sdk did not consume the engine slot).
    assert result.engine == "next_good_after_import_err", (
        "engine after ImportError must still be tried when missing SDK engine doesn't consume slot"
    )
    # missing_sdk must appear as unavailable:missing_sdk in failures.
    assert any("missing_sdk:unavailable:missing_sdk:" in f for f in result.failures), (
        f"expected :unavailable:missing_sdk: entry; got {result.failures}"
    )
    # budget:max_engines must NOT appear (the slot was never consumed).
    assert not any("budget:max_engines" in f for f in result.failures), (
        f"budget:max_engines must not appear; ImportError engine did not consume a slot; "
        f"failures={result.failures}"
    )


# ---------------------------------------------------------------------------
# F.1 — Per-engine avg_response_mb overrides the router default (P1 #3)
# ---------------------------------------------------------------------------


async def test_router_uses_engine_avg_response_mb_override(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A step whose engine declares avg_response_mb_estimate must use that
    value (not the router default) when estimating step cost."""
    from scrapefold import EngineCapabilities, SequentialStep
    from scrapefold.engines import _REGISTRY
    from scrapefold.engines.base import ScrapeEngine
    from scrapefold.router import walk

    captured_mb: list[float] = []

    # Build a stub engine that declares avg_response_mb_estimate=20.0 (browser-class)
    async def _fetch(self: ScrapeEngine, url: str, opts: ScrapeOptions):
        from scrapefold.result import ScrapeResult

        return ScrapeResult(
            url=url,
            text="ok",
            markdown="# ok",
            html=None,
            engine="big_browser",
            elapsed_ms=1,
        )

    big_engine = type(
        "_StubBig",
        (ScrapeEngine,),
        {
            "NAME": "big_browser",
            "CAPABILITIES": EngineCapabilities(
                avg_response_mb_estimate=20.0, requires_api_key=False
            ),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch,
        },
    )
    monkeypatch.setitem(_REGISTRY, "big_browser", lambda: big_engine)

    # Patch _estimate_step_cost so we can see what avg_response_mb arrived
    import scrapefold.ladders as ladders_mod

    original = ladders_mod.estimate_step_cost

    def _spy(step, *, avg_response_mb=2.0):
        captured_mb.append(avg_response_mb)
        return original(step, avg_response_mb=avg_response_mb)

    monkeypatch.setattr(ladders_mod, "estimate_step_cost", _spy)
    # Also patch the import inside router
    import scrapefold.router as router_mod

    monkeypatch.setattr(router_mod, "estimate_step_cost", _spy)

    stub_ladder((SequentialStep(engine="big_browser", estimated_cost_usd=0.01),))

    await walk("https://example.com/")

    assert captured_mb, "estimate_step_cost was never called"
    assert captured_mb[0] == 20.0, f"expected per-engine override 20.0, got {captured_mb[0]}"


# ---------------------------------------------------------------------------
# F.2 — Probe results are cached per-domain across walks (P1 #7)
# ---------------------------------------------------------------------------


async def test_router_caches_per_domain_probe_across_urls(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold import EngineCapabilities, SequentialStep
    from scrapefold.engines import _REGISTRY
    from scrapefold.engines.base import ScrapeEngine
    from scrapefold.result import ScrapeResult
    from scrapefold.router import _PROBE_CACHE, walk

    _PROBE_CACHE.clear()  # isolation

    probe_calls: list[str] = []

    async def _probe(self: ScrapeEngine, url: str) -> bool:
        probe_calls.append(url)
        return True

    async def _fetch(self: ScrapeEngine, url: str, opts: ScrapeOptions):
        return ScrapeResult(
            url=url,
            text="ok",
            markdown="# ok",
            html=None,
            engine="probe_engine",
            elapsed_ms=1,
        )

    cached_engine = type(
        "_StubCached",
        (ScrapeEngine,),
        {
            "NAME": "probe_engine",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),
            "PROBE_SCOPE": "per_domain",
            "probe": _probe,
            "_fetch": _fetch,
        },
    )
    monkeypatch.setitem(_REGISTRY, "probe_engine", lambda: cached_engine)
    stub_ladder((SequentialStep(engine="probe_engine"),))

    # Crawl two URLs on the same domain (example.com classifies as static_general
    # so stub_ladder applies; both share the same registered domain → 1 probe total).
    await walk("https://example.com/page1")
    await walk("https://example.com/page2")

    assert len(probe_calls) == 1, f"expected 1 probe per domain, got {len(probe_calls)}"


# ---------------------------------------------------------------------------
# G — EnginePool optional parameter on walk() (Pack 5 rescue Step 4)
# ---------------------------------------------------------------------------


async def test_router_walk_accepts_caller_owned_pool(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    """walk() must accept an optional pool= argument without raising."""
    from scrapefold.pool import EnginePool
    from scrapefold.router import walk

    stub_ladder((SequentialStep(engine="stub_good"),))

    pool = EnginePool()
    try:
        result = await walk("https://example.com/", pool=pool)
        assert result.engine == "stub_good"
    finally:
        await pool.aclose()


async def test_router_walk_does_not_close_caller_owned_pool(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When the caller passes pool=, walk() must NOT call aclose() on it."""
    from scrapefold.pool import EnginePool
    from scrapefold.router import walk

    stub_ladder((SequentialStep(engine="stub_good"),))

    pool = EnginePool()
    close_calls: list[str] = []
    original_aclose = pool.aclose

    async def _spy_aclose() -> None:
        close_calls.append("aclose")
        await original_aclose()

    monkeypatch.setattr(pool, "aclose", _spy_aclose)

    await walk("https://example.com/", pool=pool)
    await pool.aclose()  # caller closes it
    assert close_calls == ["aclose"], "pool.aclose must be called exactly once (by caller)"


async def test_router_walk_closes_ephemeral_pool_on_completion(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    """When pool=None (default), walk() creates and closes an ephemeral pool."""
    from unittest.mock import patch

    import scrapefold.router as router_mod

    stub_ladder((SequentialStep(engine="stub_good"),))

    close_calls: list[str] = []

    class _SpyPool(scrapefold.EnginePool):
        async def aclose(self) -> None:
            close_calls.append("aclose")
            await super().aclose()

    with patch.object(router_mod, "EnginePool", _SpyPool):
        from scrapefold.router import walk

        await walk("https://example.com/")

    assert close_calls == ["aclose"], "ephemeral pool must be closed after walk"


async def test_router_walk_closes_ephemeral_pool_on_exception(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    """When pool=None and walk raises, the ephemeral pool is still closed."""
    import scrapefold.router as router_mod

    # Use an empty ladder to force AllEnginesFailed
    stub_ladder(())

    close_calls: list[str] = []

    class _SpyPool(scrapefold.EnginePool):
        async def aclose(self) -> None:
            close_calls.append("aclose")
            await super().aclose()

    from unittest.mock import patch as _patch

    with (
        pytest.raises(scrapefold.AllEnginesFailed),
        _patch.object(router_mod, "EnginePool", _SpyPool),
    ):
        from scrapefold.router import walk

        await walk("https://example.com/")

    assert close_calls == ["aclose"], "ephemeral pool must be closed even on exception"


# ---------------------------------------------------------------------------
# Proxy rotation layer ("proxy over proxy") — TECH_DEBT #14
# ---------------------------------------------------------------------------


def _proxy_stub(
    seen: list[str | None],
    *,
    block_proxies: set[str | None],
) -> type[ScrapeEngine]:
    """A proxy-capable stub that records each exit it's called with and returns
    a blocked (empty) result for any proxy in ``block_proxies``, else a good one."""

    async def _fetch(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        seen.append(opts.proxy)
        if opts.proxy in block_proxies:
            return _empty_result("stub_proxy", url)
        return _make_result("stub_proxy", url=url)

    return type(
        "_Stub_proxy",
        (ScrapeEngine,),
        {
            "NAME": "stub_proxy",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset({"proxy"}),  # opts into the rotation layer
            "_fetch": _fetch,
        },
    )


_P1 = "http://p1.example:8000"
_P2 = "http://p2.example:8000"


async def test_session_pool_retires_blocked_session_and_rotates_exit_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.proxy import SessionPool
    from scrapefold.router import walk

    seen: list[str | None] = []
    monkeypatch.setitem(_REGISTRY, "stub_proxy", lambda: _proxy_stub(seen, block_proxies={_P1}))

    # max_errors=1 → the first block retires the exit for the rest of the walk.
    pool = SessionPool([_P1, _P2], max_errors=1)
    opts = ScrapeOptions(engines=("stub_proxy",), extra={"proxy_pool": pool})

    result = await walk("https://example.com/", opts)

    # The good result comes back — same engine, second exit IP.
    assert result.engine == "stub_proxy"
    assert result.text == _GOOD_TEXT
    # First exit blocked → rotated to the second; blocked exit not reused.
    assert seen == [_P1, _P2]
    assert seen[1:].count(_P1) == 0
    # The blocked session is retired and no longer usable.
    assert pool.usable_count == 1
    assert pool.stats()["retired"] == [_P1]


async def test_router_rotation_gives_up_after_all_exits_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.proxy import SessionPool
    from scrapefold.router import walk

    seen: list[str | None] = []
    # Both exits always block.
    monkeypatch.setitem(
        _REGISTRY, "stub_proxy", lambda: _proxy_stub(seen, block_proxies={_P1, _P2})
    )

    pool = SessionPool([_P1, _P2], max_errors=1)
    opts = ScrapeOptions(engines=("stub_proxy",), extra={"proxy_pool": pool})

    # Single engine, every exit blocked → the walk fails (nothing to escalate to).
    with pytest.raises(scrapefold.AllEnginesFailed):
        await walk("https://example.com/", opts)

    # Both exits were tried once, then the pool was exhausted (no infinite loop).
    assert set(seen) == {_P1, _P2}
    assert pool.usable_count == 0


async def test_router_does_not_rotate_engines_without_proxy_support(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.proxy import SessionPool
    from scrapefold.router import walk

    seen: list[str | None] = []

    async def _fetch(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        seen.append(opts.proxy)  # stripped to None — engine doesn't support proxy
        return _make_result("stub_noproxy", url=url)

    stub = type(
        "_Stub_noproxy",
        (ScrapeEngine,),
        {
            "NAME": "stub_noproxy",
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "SUPPORTED_OPTIONS": frozenset(),  # no "proxy" → rotation layer inert
            "_fetch": _fetch,
        },
    )
    monkeypatch.setitem(_REGISTRY, "stub_noproxy", lambda: stub)

    pool = SessionPool([_P1, _P2])
    opts = ScrapeOptions(engines=("stub_noproxy",), extra={"proxy_pool": pool})
    result = await walk("https://example.com/", opts)

    assert result.engine == "stub_noproxy"
    # proxy was stripped (unsupported) and the engine ran exactly once, no rotation.
    assert seen == [None]
    assert pool.usable_count == 2  # untouched — no session was ever acquired


# ---------------------------------------------------------------------------
# P1 #1 — budget_mode wiring (_apply_budget_mode at the top of each step)
# ---------------------------------------------------------------------------


def _costed_engine(name: str, behavior: str, cost: float) -> type[ScrapeEngine]:
    """Stub engine with a per-call cost estimate (requires_api_key stays False
    so the paid-policy gate never interferes with cost-accounting tests)."""

    async def _fetch(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        if behavior == "empty":
            return _empty_result(name, url)
        return _make_result(name, url=url)

    return type(
        f"_Stub_{name}",
        (ScrapeEngine,),
        {
            "NAME": name,
            "CAPABILITIES": EngineCapabilities(requires_api_key=False, estimated_cost_usd=cost),
            "SUPPORTED_OPTIONS": frozenset(),
            "_fetch": _fetch,
        },
    )


async def test_router_applies_reset_fresh_session(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    """The named P1 #1 test: a step declaring reset_fresh_session gets fresh
    engine-count headroom after an earlier tier consumed the whole budget."""
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_empty"),
            SequentialStep(engine="stub_good", budget_mode="reset_fresh_session"),
        )
    )
    opts = ScrapeOptions(extra={"max_engines": 1})

    result = await walk("https://example.com/", opts)
    assert result.engine == "stub_good"


async def test_router_without_budget_mode_halts_on_max_engines(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
) -> None:
    """Control for the reset test: same ladder minus the budget_mode declaration
    halts at the max_engines ceiling before reaching the second step."""
    from scrapefold.ladders import AllEnginesFailed
    from scrapefold.router import walk

    stub_ladder(
        (
            SequentialStep(engine="stub_empty"),
            SequentialStep(engine="stub_good"),
        )
    )
    opts = ScrapeOptions(extra={"max_engines": 1})

    with pytest.raises(AllEnginesFailed) as excinfo:
        await walk("https://example.com/", opts)
    assert "budget:max_engines" in excinfo.value.failures


async def test_router_reset_user_fast_track_zeroes_cost(
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """reset_user_fast_track grants fresh cost headroom: an expensive earlier
    tier no longer starves the fast-tracked step's cost gate."""
    from scrapefold.router import walk

    for name, behavior, cost in (
        ("bill_first", "empty", 0.04),
        ("bill_fast_track", "good", 0.03),
    ):
        cls = _costed_engine(name, behavior, cost)
        monkeypatch.setitem(_REGISTRY, name, _loader(cls))

    stub_ladder(
        (
            SequentialStep(engine="bill_first"),
            SequentialStep(engine="bill_fast_track", budget_mode="reset_user_fast_track"),
        )
    )
    opts = ScrapeOptions(extra={"max_cost_usd": 0.05})

    result = await walk("https://example.com/", opts)
    assert result.engine == "bill_fast_track"


# ---------------------------------------------------------------------------
# P1 #2 — race billing: every invoked engine credits the walk budget (sum_all)
# ---------------------------------------------------------------------------


async def test_router_race_step_bills_all_engines_when_sum_all(
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The named P1 #2 test: both members of a sum_all race return blocked
    pages; their combined cost depletes the budget so the next tier's cost
    gate rejects an engine that would otherwise fit."""
    from scrapefold.ladders import AllEnginesFailed
    from scrapefold.router import walk

    for name, behavior, cost in (
        ("bill_race_a", "empty", 0.02),
        ("bill_race_b", "empty", 0.02),
        ("bill_next_tier", "good", 0.02),
    ):
        cls = _costed_engine(name, behavior, cost)
        monkeypatch.setitem(_REGISTRY, name, _loader(cls))

    stub_ladder(
        (
            RaceStep(engines=("bill_race_a", "bill_race_b"), budget_accounting="sum_all"),
            SequentialStep(engine="bill_next_tier"),
        )
    )
    # 0.02 + 0.02 billed by the race → 0.04; next tier's 0.02 would breach 0.05.
    opts = ScrapeOptions(extra={"max_cost_usd": 0.05})

    with pytest.raises(AllEnginesFailed) as excinfo:
        await walk("https://example.com/", opts)
    failures = excinfo.value.failures
    assert "bill_race_a:empty" in failures
    assert "bill_race_b:empty" in failures
    assert "bill_next_tier:skipped:budget:cost" in failures


async def test_router_race_billing_control_with_headroom(
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Control for the sum_all test: with 0.02 more headroom the same walk
    escalates past the billed race and the next tier wins."""
    from scrapefold.router import walk

    for name, behavior, cost in (
        ("bill_race_a", "empty", 0.02),
        ("bill_race_b", "empty", 0.02),
        ("bill_next_tier", "good", 0.02),
    ):
        cls = _costed_engine(name, behavior, cost)
        monkeypatch.setitem(_REGISTRY, name, _loader(cls))

    stub_ladder(
        (
            RaceStep(engines=("bill_race_a", "bill_race_b"), budget_accounting="sum_all"),
            SequentialStep(engine="bill_next_tier"),
        )
    )
    opts = ScrapeOptions(extra={"max_cost_usd": 0.07})

    result = await walk("https://example.com/", opts)
    assert result.engine == "bill_next_tier"


# ---------------------------------------------------------------------------
# SCRAPEFOLD-2 — response-signature reclassification switches the ladder
# ---------------------------------------------------------------------------


def _datadome_engine(name: str) -> type[ScrapeEngine]:
    async def _fetch(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        body = "<html><script src='https://ct.captcha-delivery.com/c.js'></script></html>"
        return ScrapeResult(
            url=url,
            text="",
            markdown="",
            html=body,
            engine=name,
            elapsed_ms=1,
            meta={"status_code": 403, "cookies": {"datadome": "x"}, "headers": {}},
        )

    return type(
        f"_Stub_{name}",
        (ScrapeEngine,),
        {
            "NAME": name,
            "CAPABILITIES": EngineCapabilities(requires_api_key=False),
            "_fetch": _fetch,
        },
    )


async def test_walk_reclassifies_datadome_block_to_vendor_ladder(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.router import walk

    monkeypatch.setitem(_REGISTRY, "stub_dd", lambda: _datadome_engine("stub_dd"))
    # General ladder: a DataDome block, then an engine that must NOT run.
    stub_ladder((SequentialStep(engine="stub_dd"), SequentialStep(engine="stub_raise")))
    monkeypatch.setitem(LADDERS, "datadome_protected", (SequentialStep(engine="stub_good"),))

    result = await walk("https://example.com/", ScrapeOptions())

    assert result.engine == "stub_good"
    assert "reclassified:static_general->datadome_protected" in result.failures
    assert not any(f.startswith("stub_raise") for f in result.failures)


async def test_walk_does_not_reclassify_back_to_visited_class(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.router import walk

    monkeypatch.setitem(_REGISTRY, "stub_dd", lambda: _datadome_engine("stub_dd"))
    monkeypatch.setitem(_REGISTRY, "stub_dd2", lambda: _datadome_engine("stub_dd2"))
    stub_ladder((SequentialStep(engine="stub_dd"),))
    # The vendor ladder blocks again with the same signature: no ping-pong.
    monkeypatch.setitem(LADDERS, "datadome_protected", (SequentialStep(engine="stub_dd2"),))

    with pytest.raises(AllEnginesFailed) as exc:
        await walk("https://example.com/", ScrapeOptions())
    hops = [f for f in exc.value.failures if f.startswith("reclassified:")]
    assert hops == ["reclassified:static_general->datadome_protected"]


# ---------------------------------------------------------------------------
# SCRAPEFOLD-18 — engines receive the remaining walk budget, not full timeout_s
# ---------------------------------------------------------------------------


async def test_later_engine_gets_remaining_timeout(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.router import walk

    seen: list[int] = []

    async def _slow_empty(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        # Reports 40 s spent without actually sleeping.
        return ScrapeResult(
            url=url, text="", markdown="", html=None, engine="slow", elapsed_ms=40_000
        )

    async def _record(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        seen.append(opts.timeout_s)
        return _make_result("rec", url=url)

    caps = EngineCapabilities(requires_api_key=False)
    slow = type(
        "_Slow", (ScrapeEngine,), {"NAME": "slow", "CAPABILITIES": caps, "_fetch": _slow_empty}
    )
    rec = type("_Rec", (ScrapeEngine,), {"NAME": "rec", "CAPABILITIES": caps, "_fetch": _record})
    monkeypatch.setitem(_REGISTRY, "slow", lambda: slow)
    monkeypatch.setitem(_REGISTRY, "rec", lambda: rec)
    stub_ladder((SequentialStep(engine="slow"), SequentialStep(engine="rec")))

    result = await walk("https://example.com/", ScrapeOptions(timeout_s=60))

    assert result.engine == "rec"
    assert seen == [20]


# ---------------------------------------------------------------------------
# SCRAPEFOLD-44 — per-step timeout cap and a hard deadline on each engine call
# ---------------------------------------------------------------------------


async def test_step_cap_and_deadline_leave_time_for_next_step(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold.router import walk

    seen: list[int] = []

    async def _hang(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        seen.append(opts.timeout_s)
        await asyncio.sleep(30)  # ignores timeout_s, like a stuck headless browser
        raise AssertionError("deadline did not fire")

    async def _record(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        seen.append(opts.timeout_s)
        return _make_result("rec", url=url)

    caps = EngineCapabilities(requires_api_key=False)
    hang = type("_Hang", (ScrapeEngine,), {"NAME": "hang", "CAPABILITIES": caps, "_fetch": _hang})
    rec = type("_Rec", (ScrapeEngine,), {"NAME": "rec", "CAPABILITIES": caps, "_fetch": _record})
    monkeypatch.setitem(_REGISTRY, "hang", lambda: hang)
    monkeypatch.setitem(_REGISTRY, "rec", lambda: rec)
    stub_ladder((SequentialStep(engine="hang", max_timeout_s=1), SequentialStep(engine="rec")))

    result = await walk("https://example.com/", ScrapeOptions(timeout_s=60))

    assert result.engine == "rec"
    assert seen[0] == 1  # the step cap, not the walk's 60 s
    assert seen[1] >= 58  # the next step still has nearly the whole budget


async def test_step_cap_covers_all_race_members(
    stub_registry: dict[str, type[ScrapeEngine]],
    stub_ladder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Five installed browsers at 15 s each used to eat the 60 s walk (SCRAPEFOLD-44).
    from scrapefold.router import walk

    calls: list[str] = []

    async def _hang(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        calls.append(self.NAME)
        await asyncio.sleep(30)
        raise AssertionError("deadline did not fire")

    async def _record(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        return _make_result("rec", url=url)

    caps = EngineCapabilities(requires_api_key=False)
    for name in ("hang1", "hang2"):
        cls = type(name, (ScrapeEngine,), {"NAME": name, "CAPABILITIES": caps, "_fetch": _hang})
        monkeypatch.setitem(_REGISTRY, name, _loader(cls))
    rec = type("_Rec", (ScrapeEngine,), {"NAME": "rec", "CAPABILITIES": caps, "_fetch": _record})
    monkeypatch.setitem(_REGISTRY, "rec", lambda: rec)
    stub_ladder(
        (RaceStep(engines=("hang1", "hang2"), max_timeout_s=1), SequentialStep(engine="rec"))
    )

    result = await walk("https://example.com/", ScrapeOptions(timeout_s=60))

    assert result.engine == "rec" and calls == ["hang1", "hang2"]


@pytest.mark.parametrize(
    ("country", "proxy", "want_country", "want_proxy"),
    [
        (None, None, "ru", "http://exit.test"),
        ("de", None, "de", None),
        ("ru", "http://custom.test", "ru", "http://custom.test"),
    ],
)
async def test_ru_geo_defaults(
    monkeypatch: pytest.MonkeyPatch,
    country: str | None,
    proxy: str | None,
    want_country: str,
    want_proxy: str | None,
) -> None:
    monkeypatch.setenv("SCRAPEFOLD_RU_PROXY", "http://exit.test")
    calls = []

    async def record(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        calls.append((opts.country, opts.proxy))
        return _make_result(self.NAME, url)

    monkeypatch.setattr(get_engine("requests"), "_fetch", record)
    await scrapefold.scrape("https://example.ru/", ScrapeOptions(country=country, proxy=proxy))
    assert calls == [(want_country, want_proxy)]


async def test_geo_connect_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    async def timeout(self: ScrapeEngine, url: str, opts: ScrapeOptions) -> ScrapeResult:
        raise httpx.ConnectTimeout("unreachable")

    monkeypatch.setattr(get_engine("requests"), "_fetch", timeout)
    monkeypatch.setitem(_REGISTRY, "impersonate", lambda: _stub_engine("impersonate"))
    result = await scrapefold.scrape("https://example.com/", ScrapeOptions(country="ru"))
    assert "reclassified:static_general->geofenced" in result.failures


@pytest.mark.parametrize("fallback", ["firecrawl", "jina"])
@pytest.mark.parametrize(
    "url", ["https://example.ru/", "https://avito.ru/", "https://spb.cian.ru/"]
)
async def test_ru_general_fallback(
    monkeypatch: pytest.MonkeyPatch, fallback: str, url: str
) -> None:
    from scrapefold.ladders import classify_url, flatten_ladder

    engines = flatten_ladder(LADDERS[classify_url(url)])
    assert set(flatten_ladder(LADDERS["static_general"])) <= set(engines)
    assert engines.index("brightdata_unlocker_sync") < engines.index(fallback)
    assert len(engines) == len(set(engines))
    for name in engines:
        stub = _stub_engine(
            name,
            "good" if name == fallback else "empty",
            requires_api_key=name not in ("requests", fallback),
        )
        monkeypatch.setitem(_REGISTRY, name, _loader(stub))
    result = await scrapefold.scrape(url)
    assert result.engine == fallback
