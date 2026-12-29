"""Multi-engine web search with Reciprocal Rank Fusion.

``search(query)`` fans out to several SERP engines concurrently and merges their
ranked lists with RRF, producing deduped results with explainable per-engine
score breakdowns. Scrapefold delegates its compatibility ``search()`` API here;
query in, ranked results out.
"""

from __future__ import annotations

from enrichfold.search.answer import (
    AnswerEngine,
    AnswerEngineUnavailable,
    AnswerResult,
    Citation,
    GeminiAnswerEngine,
    GrokAnswerEngine,
    OpenAIAnswerEngine,
    OpenRouterAnswerEngine,
    PerplexityAnswerEngine,
    ask,
)
from enrichfold.search.api import search, search_detailed
from enrichfold.search.engines import get_search_engine, list_search_engine_names
from enrichfold.search.engines.base import SearchEngine, SearchEngineError
from enrichfold.search.fusion import fuse, reciprocal_rank_fusion
from enrichfold.search.options import SearchOptions
from enrichfold.search.people import PeopleSearchProvider, PersonProfile, search_people
from enrichfold.search.places import Place, PlacesResult, find_places
from enrichfold.search.places_browser import find_places_browser
from enrichfold.search.provenance import Evidence, ground_value
from enrichfold.search.types import EngineStat, SearchHit, SearchResult, SearchRun

__all__ = [
    "AnswerEngine",
    "AnswerEngineUnavailable",
    "AnswerResult",
    "Citation",
    "EngineStat",
    "Evidence",
    "GeminiAnswerEngine",
    "GrokAnswerEngine",
    "OpenAIAnswerEngine",
    "OpenRouterAnswerEngine",
    "PeopleSearchProvider",
    "PerplexityAnswerEngine",
    "PersonProfile",
    "Place",
    "PlacesResult",
    "SearchEngine",
    "SearchEngineError",
    "SearchHit",
    "SearchOptions",
    "SearchResult",
    "SearchRun",
    "ask",
    "find_places",
    "find_places_browser",
    "fuse",
    "get_search_engine",
    "ground_value",
    "list_search_engine_names",
    "reciprocal_rank_fusion",
    "search",
    "search_detailed",
    "search_people",
]
