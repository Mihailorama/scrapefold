"""Public ``search()`` entrypoint — fan out to engines, fuse with RRF.

``search(query)`` queries every available search engine concurrently and merges
their ranked lists with Reciprocal Rank Fusion, producing explainable
per-result scores. Engines that error are logged and skipped; the search only
fails if *every* engine fails.
"""

from __future__ import annotations

import asyncio
import logging

from enrichfold.search.engines import get_search_engine, list_search_engine_names
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.fusion import reciprocal_rank_fusion
from enrichfold.search.options import SearchOptions
from enrichfold.search.types import SearchHit, SearchResult

logger = logging.getLogger(__name__)

_KEYLESS_FALLBACK: tuple[str, ...] = ("duckduckgo",)


def _instantiate(name: str) -> SearchEngine | None:
    """Return an engine instance for ``name``, or ``None`` if the name is unknown."""
    try:
        return get_search_engine(name)()
    except KeyError:
        logger.warning("unknown search engine %r, skipping", name)
        return None


# Batch jobs, regional Yandex and paid specialist searches require explicit selection.
_NOT_DEFAULT: frozenset[str] = frozenset(
    {"dataforseo_standard", "serpapi_yandex", "sproutsdata", "reddit", "lurkapi"}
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
    opts = opts or SearchOptions()
    if opts.extra.get("reddit_subreddit"):
        if opts.engines and opts.engines != ("reddit",):
            raise SearchEngineError("reddit", "Subreddit filters require the reddit engine alone")
        opts = opts.with_updates(engines=("reddit",))
    engines = _select_engines(opts)

    outcomes = await asyncio.gather(
        *(engine.search(query, opts) for engine in engines),
        return_exceptions=True,
    )

    per_engine: dict[str, list[SearchHit]] = {}
    for engine, outcome in zip(engines, outcomes, strict=True):
        if (
            engine.NAME in ("reddit", "sproutsdata", "lurkapi")
            and len(engines) == 1
            and isinstance(outcome, SearchEngineError)
        ):
            raise outcome
        if isinstance(outcome, BaseException):
            logger.warning("search engine %s failed: %s", engine.NAME, outcome)
            continue
        # ``google`` answers through one provider; credit that provider.
        per_engine[outcome[0].engine if outcome else engine.NAME] = outcome

    if not per_engine:
        raise SearchEngineError("search", "all search engines failed")

    fused = reciprocal_rank_fusion(per_engine, k=opts.rrf_k)
    return fused[: opts.count]


__all__ = ["search"]
