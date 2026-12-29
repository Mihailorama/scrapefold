"""Synthetic fixtures for https://dashboard.sproutsdata.ai/openapi.json."""

import json
import os

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from enrichfold import Claim, Entity, Evidence, SproutsDataProvider
from enrichfold.search import SearchOptions, search
from enrichfold.search.api import _default_engines
from scrapefold.cli import app

META = {
    "request_id": "test",
    "as_of": "2026-12-20T12:00:00Z",
    "charged_usd": "0.0010",
    "credits_charged": 1.5,
}
PROFILE = "https://www.linkedin.com/in/example"


@pytest.mark.parametrize(
    ("entity", "endpoint", "by", "value", "found"),
    [
        (Entity.company(domain="example.org"), "companies", "domain", "example.org", True),
        (Entity.person(linkedin_url=PROFILE), "people", "li_url", PROFILE, False),
        (Entity.person(id="p1"), "people", "id", "p1", True),
    ],
)
def test_lookup(entity, endpoint, by, value, found, httpx_mock: HTTPXMock):
    hit = {
        "id": value,
        "query": value,
        "category": entity.kind,
        "found": found,
        "matched_by": by,
        "total": int(found),
        "matches": [{"id": "a", "name": "Example", "url": "https://example.org"}] if found else [],
    }
    httpx_mock.add_response(json={"meta": META, "results": [hit], "total": 1})

    def mapper(subject, rows):
        assert found and subject == entity
        (row,) = rows
        return [Claim("name", row["name"], Evidence(row["url"], META["as_of"], 1))]

    output = SproutsDataProvider(mapper, api_key="test").research(entity)
    request = httpx_mock.get_request()
    assert request.method == "POST" and request.headers["X-API-Key"] == "test"
    assert str(request.url) == f"https://api.sproutsdata.ai/v1/entities/{endpoint}"
    assert json.loads(request.content) == {"by": by, "ids": [value]}
    assert output.metadata["found"] == str(found).lower()
    assert output.metadata["charged_usd"] == "0.0010"
    assert output.metadata["credits_charged"] == "1.5"
    assert [claim.value for claim in output.claims] == (["Example"] if found else [])


@pytest.mark.parametrize("category", ["news_article", "funding_round", "job_opening"])
def test_document_search(category, monkeypatch, httpx_mock: HTTPXMock):
    monkeypatch.setenv("SPROUTS_API_KEY", "test")
    assert "sproutsdata" not in {engine.NAME for engine in _default_engines()}
    url_field = "link" if category == "news_article" else "source_url"
    rows = [
        {
            "id": "a",
            "category": category,
            "title": "Hiring",
            url_field: "https://example.org/jobs",
            "summary": "Remote",
        },
        {"id": "b", "category": category},
    ]
    httpx_mock.add_response(
        json={
            "results": rows,
            "meta": META,
            "total": 2,
            "total_is_estimate": False,
            "has_more": False,
        }
    )
    query = "tools" if category == "news_article" else f"{category}: tools"
    result = CliRunner().invoke(
        app, ["search", query, "--engines", "sproutsdata", "--count", "2", "--json"]
    )
    assert result.exit_code == 0, result.output
    request = httpx_mock.get_request()
    assert str(request.url) == "https://api.sproutsdata.ai/v1/search"
    assert request.method == "POST" and request.headers["X-API-Key"] == "test"
    assert json.loads(request.content) == {"query": "tools", "category": category, "limit": 2}
    output = json.loads(result.stdout)
    assert output["engines"][0]["cost_units"] == float(META["charged_usd"])
    (row,) = output["results"]
    assert row["engine"] == "sproutsdata" and row["url"] == rows[0][url_field]
    assert row["title"] == "Hiring" and row["snippet"] == "Remote"


def test_key_required(monkeypatch, httpx_mock: HTTPXMock):
    monkeypatch.setenv("SPROUTS_API_KEY", " ")
    with pytest.raises(ValueError, match="SPROUTS_API_KEY"):
        SproutsDataProvider(lambda *_: ())
    result = CliRunner().invoke(app, ["search", "news", "--engines", "sproutsdata", "--json"])
    assert result.exit_code == 1 and "SPROUTS_API_KEY" in json.loads(result.stdout)["error"]
    assert not httpx_mock.get_requests()


@pytest.mark.paid
@pytest.mark.skipif(not os.getenv("SPROUTS_API_KEY"), reason="requires a paid SproutsData key")
def test_live_company():
    output = SproutsDataProvider(lambda *_: ()).research(Entity.company(domain="example.org"))
    assert output.metadata["found"] in ("true", "false")


@pytest.mark.paid
@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("SPROUTS_API_KEY"), reason="requires a paid SproutsData key")
async def test_live_search():
    assert await search("technology", SearchOptions(engines=("sproutsdata",), count=1))
