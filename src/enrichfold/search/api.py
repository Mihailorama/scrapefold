"""Public ``search()`` entrypoint — fan out to engines, fuse with RRF.

``search(query)`` queries every available search engine concurrently and merges
their ranked lists with Reciprocal Rank Fusion, producing explainable
per-result scores. Engines that error are logged and skipped; the search only
fails if *every* engine fails.
"""

from __future__ import annotations

import asyncio
import logging
from time import monotonic

from enrichfold.research import _safe_error
from enrichfold.search.engines import get_search_engine, list_search_engine_names
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.fusion import reciprocal_rank_fusion
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import EngineStat, SearchHit, SearchResult, SearchRun

logger = logging.getLogger(__name__)

_KEYLESS_FALLBACK: tuple[str, ...] = ("duckduckgo",)
_DEFAULT_WAIT_S = 5.0


def _instantiate(name: str) -> SearchEngine | None:
    """Return an engine instance for ``name``, or ``None`` if the name is unknown."""
    try:
        return get_search_engine(name)()
    except KeyError:
        logger.warning("unknown search engine %r, skipping", name)
        return None


# Batch jobs, SerpAPI Bing, regional Yandex and paid specialist searches require explicit selection.
# So do Perplexity and Firecrawl: hosts already hold those keys for answers and page fetches, and
# joining the default would add a paid call to every search.
_NOT_DEFAULT: frozenset[str] = frozenset(
    {
        "dataforseo_standard",
        "firecrawl",
        "leadocean",
        "lurkapi",
        "perplexity",
        "reddit",
        "serpapi_bing",
        "serpapi_yandex",
        "socialfetch",
        "sproutsdata",
    }
)


def _default_engines() -> list[SearchEngine]:
    """Every available engine; Google SERP providers collapse into ``google``
    (the cheapest ready one, with fallback), so a query is paid once."""
    from enrichfold.search.engines.google_search import GOOGLE_ORDER

    engines: list[SearchEngine] = []
    for name in list_search_engine_names():
        if name in GOOGLE_ORDER or name in _NOT_DEFAULT:
            continue
        engine = _instantiate(name)
        if engine is not None and engine.is_available():
            engines.append(engine)
    return engines


def _select_engines(opts: SearchOptions) -> list[SearchEngine]:
    if opts.engines:
        selected = [engine for name in opts.engines if (engine := _instantiate(name)) is not None]
    else:
        selected = _default_engines()
    if not selected:
        selected = [engine for name in _KEYLESS_FALLBACK if (engine := _instantiate(name))]
    return selected


async def search(query: str, opts: SearchOptions | None = None) -> list[SearchResult]:
    """Search across multiple engines concurrently and RRF-fuse the results."""
    return (await search_detailed(query, opts, raise_on_failure=True)).results


async def search_detailed(
    query: str, opts: SearchOptions | None = None, *, raise_on_failure: bool = False
) -> SearchRun:
    """Keep every attempt, even if all fail. Set raise_on_failure for search() errors."""
    opts = opts or SearchOptions()
    if opts.extra.get("reddit_subreddit"):
        if opts.engines and opts.engines != ("reddit",):
            raise SearchEngineError("reddit", "Subreddit filters require the reddit engine alone")
        opts = opts.with_updates(engines=("reddit",))
    engines = _select_engines(opts)

    elapsed_ms = [0] * len(engines)
    nonempty = 0

    async def attempt(index: int, engine: SearchEngine) -> list[SearchHit]:
        nonlocal nonempty
        started = monotonic()
        try:
            hits = await engine.search(query, opts)
            if hits:
                nonempty += 1
            return hits
        finally:
            elapsed_ms[index] = int((monotonic() - started) * 1000)

    tasks = [asyncio.create_task(attempt(i, engine)) for i, engine in enumerate(engines)]
    pending = set(tasks)
    try:
        if pending:
            timeout = None if opts.engines else _DEFAULT_WAIT_S
            _, pending = await asyncio.wait(tasks, timeout=timeout)
            while pending and nonempty < 3:
                _, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
    finally:
        # Drain even on caller cancellation, keeping selection order for fusion.
        for task in pending:
            task.cancel()
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

    stats: list[EngineStat] = []
    per_engine: dict[str, list[SearchHit]] = {}
    for engine, task, outcome, ms in zip(engines, tasks, outcomes, elapsed_ms, strict=True):
        cost = engine.reported_cost_usd
        records, credits = engine.records_used, engine.credits_charged
        if task in pending:
            outcome = SearchEngineError(engine.NAME, "cancelled after enough engines returned hits")
        if isinstance(outcome, BaseException):
            if (
                raise_on_failure
                and len(engines) == 1
                and engine.NAME in ("reddit", "sproutsdata", "lurkapi", "leadocean", "socialfetch")
                and isinstance(outcome, SearchEngineError)
            ):
                raise outcome
            # A wrapped timeout can have an empty message. Keep its exception name.
            error = _safe_error(outcome)
            if isinstance(outcome, SearchEngineError) and not outcome.message and outcome.__cause__:
                error = type(outcome.__cause__).__name__
            logger.warning("search engine %s failed: %s", engine.NAME, error)
            stats.append(EngineStat(engine.NAME, ms, False, error, cost, 0, records, credits))
            continue
        if cost is None:
            cost = engine.ESTIMATED_COST_USD
        stats.append(EngineStat(engine.NAME, ms, True, None, cost, len(outcome), records, credits))
        # ``google`` answers through one provider; credit that provider.
        per_engine[outcome[0].engine if outcome else engine.NAME] = outcome

    if raise_on_failure and not per_engine:
        raise SearchEngineError("search", "all search engines failed")

    fused = reciprocal_rank_fusion(per_engine, k=opts.rrf_k)
    return SearchRun(fused[: opts.count], stats)


__all__ = ["search", "search_detailed"]
