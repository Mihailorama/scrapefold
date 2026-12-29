"""Ground a field value in search results without fetching pages (ENRICHFOLD-6)."""

from __future__ import annotations

from dataclasses import dataclass

from enrichfold.grounding import find_citations
from enrichfold.search.types import SearchResult


@dataclass(frozen=True)
class Evidence:
    """The best supporting search result and the strength of the match."""

    url: str
    title: str
    snippet: str
    source_date: str | None
    provider: tuple[str, ...]
    support_count: int
    confidence: float


def ground_value(value: str, results: list[SearchResult]) -> Evidence | None:
    """Return the best-ranked result containing every comma-separated part.

    Match substrings in one result's combined title and snippet, ignoring case
    and collapsing whitespace. Confidence starts at 0.7 for one supporting
    result and rises by 0.1 per additional result, capped at 0.95. Each result
    counts once regardless of how many engines returned it. A blank value or
    no match returns None. A fallback confidence of 0.3 is the caller's choice.
    """
    parts = value.split(",")
    matches = [
        result
        for result in results
        if find_citations(f"{result.title} {result.snippet}", parts).coverage == 1
    ]
    if not matches:
        return None

    best = min(matches, key=lambda result: result.rank)
    count = len(matches)
    return Evidence(
        url=best.url,
        title=best.title,
        snippet=best.snippet,
        source_date=best.published_at,
        provider=best.engines,
        support_count=count,
        confidence=min(0.95, round(0.7 + 0.1 * (count - 1), 2)),
    )
