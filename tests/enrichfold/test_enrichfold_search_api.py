"""Offline search fan-out and fusion with fake engines and mocked receipts."""

from __future__ import annotations

import asyncio

import pytest

from enrichfold.search import EngineStat, SearchRun, search, search_detailed
from enrichfold.search import engines as engines_mod
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit


class _FakeA(SearchEngine):
    NAME = "fake_a"
    REQUIRES_API_KEY = False
    ESTIMATED_COST_USD = 0.0

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        return [SearchHit(url="https://one.com"), SearchHit(url="https://two.com")]


class _FakeB(SearchEngine):
    NAME = "fake_b"
    REQUIRES_API_KEY = False

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        return [SearchHit(url="https://two.com"), SearchHit(url="https://three.com")]


class _Late(_FakeA):
    NAME = "late"

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        await asyncio.sleep(0.01)
        return [SearchHit(url="https://two.com")]


class _Empty(_FakeA):
    NAME = "empty"

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        return []


class _Blocked(_FakeA):
    NAME = "blocked"

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.cleaned_up = False

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        self.started.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            self.cleaned_up = True
        return []


class _FakeBoom(SearchEngine):
    NAME = "fake_boom"
    REQUIRES_API_KEY = False

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        raise RuntimeError("boom")


class _FakeTimeout(SearchEngine):
    NAME = "fake_timeout"

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        async with asyncio.timeout(0):
            await asyncio.sleep(0)
        return []


def _patch_registry(monkeypatch: pytest.MonkeyPatch, mapping: dict) -> None:
    monkeypatch.setattr(engines_mod, "_REGISTRY", mapping)


async def test_fans_out_and_fuses(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_registry(monkeypatch, {"fake_a": lambda: _FakeA, "fake_b": lambda: _FakeB})

    results = await search("q")

    # two.com is returned by both engines -> ranks first via RRF consensus.
    assert [r.url for r in results] == [
        "https://two.com",
        "https://one.com",
        "https://three.com",
    ]
    assert results[0].consensus == 2
    assert set(results[0].score_breakdown) == {"fake_a", "fake_b"}


async def test_count_truncates_fused_output(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_registry(monkeypatch, {"fake_a": lambda: _FakeA, "fake_b": lambda: _FakeB})

    results = await search("q", SearchOptions(count=2))

    assert len(results) == 2
    assert results[0].url == "https://two.com"


async def test_one_engine_failing_still_yields_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_registry(monkeypatch, {"fake_a": lambda: _FakeA, "fake_boom": lambda: _FakeBoom})

    results = await search("q")

    assert {r.url for r in results} == {"https://one.com", "https://two.com"}
    assert all(r.engines == ("fake_a",) for r in results)


@pytest.mark.parametrize("status", [402, 432])
async def test_http_failure_does_not_block_search(status, monkeypatch, httpx_mock):
    from enrichfold.search.engines.keenable_search import KeenableSearchEngine

    monkeypatch.setattr(
        "enrichfold.search.api._default_engines", lambda: [KeenableSearchEngine("test"), _FakeA()]
    )
    httpx_mock.add_response(status_code=status)
    run = await search_detailed("q", raise_on_failure=True)
    failed, ok = run.engines
    assert not failed.ok and failed.error and str(status) in failed.error
    assert ok.ok and run.results[0].engines == ("fake_a",)


@pytest.mark.parametrize("wait_s", [0.03, 0.0], ids=["third-before-cutoff", "third-after-cutoff"])
async def test_default_waits_for_time_and_three_nonempty_engines(monkeypatch, wait_s):
    blocked = _Blocked()
    engines = [_Late(), _FakeB(), _Empty(), _FakeBoom(), _FakeA(), blocked]
    monkeypatch.setattr("enrichfold.search.api._default_engines", lambda: engines)
    monkeypatch.setattr("enrichfold.search.api._DEFAULT_WAIT_S", wait_s)

    loop = asyncio.get_running_loop()
    started = loop.time()
    async with asyncio.timeout(1):
        run = await search_detailed("q")

    assert loop.time() - started >= wait_s
    assert [s.engine for s in run.engines] == [e.NAME for e in engines]
    assert list(run.results[0].score_breakdown) == ["late", "fake_b", "fake_a"]
    stopped = run.engines[-1]
    assert not stopped.ok and stopped.results == 0
    assert stopped.error and "cancelled" in stopped.error
    assert stopped.ms > 0
    assert blocked.cleaned_up


async def test_default_finishes_with_fewer_than_three_answers(monkeypatch):
    monkeypatch.setattr("enrichfold.search.api._DEFAULT_WAIT_S", 0)
    monkeypatch.setattr("enrichfold.search.api._default_engines", lambda: [_FakeA(), _Late()])
    run = await search_detailed("q")
    assert run.results[0].consensus == 2


async def test_explicit_engines_wait_for_every_answer(monkeypatch):
    monkeypatch.setattr("enrichfold.search.api._DEFAULT_WAIT_S", 0)
    _patch_registry(monkeypatch, {"a": lambda: _FakeA, "b": lambda: _FakeB, "late": lambda: _Late})
    opts = SearchOptions(engines=("a", "b", "a", "late"))
    run = await search_detailed("q", opts)
    assert all(s.ok for s in run.engines)
    assert "late" in run.results[0].engines


async def test_outer_cancellation_drains_engines(monkeypatch):
    engines = [_Blocked(), _Blocked()]
    monkeypatch.setattr("enrichfold.search.api._default_engines", lambda: engines)
    async with asyncio.timeout(1):
        task = asyncio.create_task(search_detailed("q"))
        for engine in engines:
            await engine.started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert all(engine.cleaned_up for engine in engines)


async def test_all_engines_failing_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enrichfold.search.api._DEFAULT_WAIT_S", 0)
    monkeypatch.setattr(
        "enrichfold.search.api._default_engines", lambda: [_FakeBoom(), _FakeTimeout()]
    )

    run = await search_detailed("q")
    assert run.results == []
    assert len(run.engines) == 2 and not any(s.ok for s in run.engines)

    with pytest.raises(SearchEngineError) as exc_info:
        await search("q")

    assert exc_info.value.engine == "search"


async def test_detailed_keeps_attempts_in_order_before_fusion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_registry(
        monkeypatch,
        {
            "fake_a": lambda: _FakeA,
            "fake_b": lambda: _FakeB,
            "fake_boom": lambda: _FakeBoom,
            "fake_timeout": lambda: _FakeTimeout,
        },
    )
    opts = SearchOptions(engines=("fake_timeout", "fake_b", "fake_boom", "fake_a"), count=1)
    run = await search_detailed("q", opts)

    assert isinstance(run, SearchRun)
    assert run.results == await search("q", opts)
    assert len(run.results) == 1 and run.results[0].consensus == 2
    assert tuple(s.engine for s in run.engines) == opts.engines
    assert all(s.ms >= 0 for s in run.engines)
    timed_out, unknown, failed, free = run.engines
    assert not timed_out.ok and timed_out.error == "TimeoutError" and timed_out.results == 0
    assert not failed.ok and failed.error and "boom" in failed.error and failed.results == 0
    assert failed.cost_units is timed_out.cost_units is None
    assert unknown == EngineStat("fake_b", unknown.ms, True, None, None, 2)
    assert free == EngineStat("fake_a", free.ms, True, None, 0.0, 2)


@pytest.mark.parametrize("charge", [0.0, 0.006, None])
async def test_detailed_empty_receipt_or_estimate(charge, httpx_mock, monkeypatch):
    from enrichfold.search.engines.exa_search import ExaSearchEngine

    monkeypatch.setenv("EXA_API_KEY", "test")
    httpx_mock.add_response(json={"results": [], "costDollars": {"total": charge}})
    run = await search_detailed("q", SearchOptions(engines=("exa",)))
    assert run.results == []
    (stat,) = run.engines
    expected = charge if charge is not None else ExaSearchEngine.ESTIMATED_COST_USD
    assert stat == EngineStat("exa", stat.ms, True, None, expected, 0)


async def test_google_cost_follows_fallback_provider(monkeypatch, httpx_mock):
    from enrichfold.search.engines.serper_search import SerperSearchEngine

    monkeypatch.setattr(
        "enrichfold.search.engines.google_search.ready_google_engines",
        lambda: [_FakeBoom(), SerperSearchEngine("test")],
    )
    httpx_mock.add_response(json={"organic": [{"link": "https://example.org"}]})
    run = await search_detailed("q", SearchOptions(engines=("google",)))
    assert run.results[0].engines == ("serper",)
    (stat,) = run.engines
    assert stat.engine == "google" and stat.cost_units == SerperSearchEngine.ESTIMATED_COST_USD


async def test_explicit_engines_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_registry(monkeypatch, {"fake_a": lambda: _FakeA, "fake_b": lambda: _FakeB})

    results = await search("q", SearchOptions(engines=("fake_a",)))

    # only fake_a queried -> its two urls, no fake_b-only "three.com"
    assert {r.url for r in results} == {"https://one.com", "https://two.com"}
