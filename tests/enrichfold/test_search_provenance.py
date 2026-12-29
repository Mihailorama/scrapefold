"""Grounding and publication dates from invented search responses."""

import pytest
from pytest_httpx import HTTPXMock

from enrichfold.search import (
    Evidence,
    SearchOptions,
    SearchResult,
    get_search_engine,
    ground_value,
    search,
)

URL = "https://press.test/launch"
DAY = "2026-02-04"
STAMP = "2026-02-04T23:30:00-05:00"


@pytest.mark.parametrize("engines", [("keenable", "exa", "tavily"), ("tavily", "exa", "keenable")])
async def test_ground_fused_result_once_with_earliest_date(
    engines, httpx_mock: HTTPXMock, monkeypatch
):
    monkeypatch.setenv("KEENABLE_API_KEY", "test")
    monkeypatch.setenv("EXA_API_KEY", "test")
    monkeypatch.setenv("TAVILY_API_KEY", "test")
    httpx_mock.add_response(
        url="https://api.keenable.ai/v1/search",
        json={"results": [{"url": URL, "title": "North Works", "published_at": STAMP}]},
    )
    httpx_mock.add_response(
        url="https://api.exa.ai/search",
        json={
            "results": [
                {"url": URL + "/", "text": "Makes\nsolar   panels", "publishedDate": "2025-11-03"}
            ]
        },
    )
    httpx_mock.add_response(
        url="https://api.tavily.com/search",
        json={"results": [{"url": URL, "published_date": None}]},
    )
    results = await search("solar", SearchOptions(engines=engines))
    (result,) = results
    assert result.published_at == "2025-11-03"
    assert result.raw_by_engine["keenable"]["published_at"] == STAMP
    assert ground_value("  SOLAR panels, north\tworks ", results) == Evidence(
        url=URL,
        title="North Works",
        snippet="Makes\nsolar   panels",
        source_date="2025-11-03",
        provider=("exa", "keenable", "tavily"),
        support_count=1,
        confidence=0.7,
    )


@pytest.mark.parametrize(
    ("count", "confidence"), [(1, 0.7), (2, 0.8), (3, 0.9), (4, 0.95), (8, 0.95)]
)
def test_best_rank_and_confidence(count, confidence):
    results = [
        SearchResult(url=f"{URL}/{rank}", title="Solar", snippet="panels", rank=rank)
        for rank in range(count, 0, -1)
    ]
    results.append(SearchResult(url=URL, title="Solar", rank=0))
    evidence = ground_value("solar panels", results)
    assert evidence is not None
    assert evidence.url == f"{URL}/1"
    assert evidence.source_date is None
    assert evidence.support_count == count
    assert evidence.confidence == confidence


@pytest.mark.parametrize("value", ["North, Solar", "launch", " ", ", ,"])
def test_no_match_or_parts_split_across_sources(value):
    results = [
        SearchResult(url=URL, title="North"),
        SearchResult(url="https://news.test/", snippet="Solar"),
    ]
    assert ground_value(value, results) is None
    assert ground_value(value, []) is None


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        ("keenable", {"results": [{"url": URL, "published_at": STAMP}]}),
        ("twingly", {"documents": [{"url": URL, "published_at": STAMP}]}),
        ("exa", {"results": [{"url": URL, "publishedDate": STAMP}]}),
        ("browserbase", {"results": [{"url": URL, "publishedDate": STAMP}]}),
        ("parallel", {"results": [{"url": URL, "publish_date": DAY}]}),
        ("linkup", {"results": [{"url": URL, "publishedAt": DAY}]}),
        ("you", {"results": {"web": [{"url": URL, "page_age": STAMP}]}}),
        ("you", {"results": {"news": [{"url": URL, "page_age": STAMP}]}}),
        ("jina", {"data": [{"url": URL, "publishedTime": STAMP}]}),
        ("tavily", {"results": [{"url": URL, "published_date": "Wed, 04 Feb 2026 12:00:00 GMT"}]}),
        ("nimble", {"results": [{"url": URL, "published_date": DAY}]}),
        ("seltz", {"documents": [{"url": URL, "published_date": STAMP}]}),
        ("tinyfish", {"results": [{"url": URL, "date": DAY}]}),
        ("serper", {"organic": [{"link": URL, "date": "Feb 4, 2026"}]}),
        ("serper", {"news": [{"link": URL, "date": DAY}]}),
        ("brightdata", {"organic": [{"link": URL, "date": DAY}]}),
        ("scrapingdog", {"organic_results": [{"link": URL, "date": DAY}]}),
        ("searchapi", {"organic_results": [{"link": URL, "date": "today", "iso_date": STAMP}]}),
        ("serpapi_google", {"organic_results": [{"link": URL, "date": "February 4, 2026"}]}),
        ("serpapi_yandex", {"organic_results": [{"link": URL, "date": "4 Feb 2026"}]}),
        ("outscraper", {"data": [[{"link": URL, "date": DAY}]]}),
        ("treg", {"output": {"results": [{"url": URL, "published_at": STAMP}]}}),
        (
            "sproutsdata",
            {
                "results": [
                    {
                        "category": "news_article",
                        "url": URL,
                        "title": "Launch",
                        "published_at": STAMP,
                    }
                ]
            },
        ),
    ],
)
async def test_provider_publication_date(name, payload, httpx_mock: HTTPXMock):
    httpx_mock.add_response(json=payload)
    (hit,) = await get_search_engine(name)("test").search("launch")
    assert hit.published_at == DAY


@pytest.mark.parametrize("date", [None, "", "2 days ago", "2026-02-31", 2026, {"year": 2026}])
async def test_unusable_dates_do_not_drop_hits_or_use_crawl_time(date, httpx_mock: HTTPXMock):
    row = {"url": URL, "published_at": date, "acquired_at": STAMP}
    httpx_mock.add_response(json={"results": [row]})
    (hit,) = await get_search_engine("keenable")("test").search("launch")
    assert hit.published_at is None
    assert hit.raw == row
