"""Synthetic LeadOcean v1 fixtures (SCRAPEFOLD-105)."""

import json
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from enrichfold import LeadOceanClient, LeadOceanPerson, cli, leadocean
from enrichfold.search import (
    PeopleSearchProvider,
    PersonProfile,
    SearchOptions,
    get_search_engine,
    search_people,
)
from enrichfold.search.api import _default_engines

URL = "https://www.linkedin.com/in/example-lead"
JOB = {"job_title": "VP Sales", "company_name": "Example"}
ROW = {
    "profile_data": {
        "profile_full_name": "Example Lead",
        "profile_url": URL,
        "profile_headline": "B2B software",
        "profile_address": {"city": "Berlin", "state": None, "country_code": "DE"},
    },
    "contact_data": {"contact_current_experiences": [JOB]},
}
LEAD = PersonProfile(
    "Example Lead", "VP Sales", "Example", "Berlin, DE", URL, "leadocean", "B2B software"
)
TERMS: dict[str, Any] = dict(
    role=" VP Sales ", company="Example", location="Berlin", keywords="B2B"
)
FILTERS = dict(title=["VP Sales"], companyName=["Example"], city=["Berlin"], keywords=["B2B"])


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    now = [0.0]

    async def advance(seconds):
        now[0] += seconds

    monkeypatch.setattr(leadocean, "_next_start", 0.0)
    monkeypatch.setattr(leadocean, "monotonic", lambda: now[0])
    monkeypatch.setattr(leadocean, "sleep", advance)
    monkeypatch.setenv("LEADOCEAN_API_KEY", "test")
    return now


def respond(mock: HTTPXMock, path, body, data, credits=1, **meta):
    mock.add_response(
        method="POST",
        url=f"https://api.leadocean.io/v1/{path}",
        match_headers={"x-api-key": "test"},
        match_json=body,
        json={"success": True, "data": data, "meta": {"credits": credits, **meta}},
    )


async def test_people_size_and_provider(httpx_mock: HTTPXMock):
    client = LeadOceanClient()
    respond(
        httpx_mock,
        "people/search",
        dict(FILTERS, count=True, limit=1),
        [],
        credits=0,
        countOnly=True,
        total=14,
        records=1,
    )
    assert (await client.count_people(**TERMS))["total"] == 14
    assert client.records_used == 0
    respond(httpx_mock, "people/search", dict(FILTERS, limit=2), [ROW], records=2)
    provider: PeopleSearchProvider = client.search_people
    assert await search_people(**TERMS, provider=provider, opts=SearchOptions(count=2)) == [LEAD]
    assert client.records_used == 1


async def test_people_without_url_and_mixed_search(httpx_mock: HTTPXMock, monkeypatch):
    assert "leadocean" not in {e.NAME for e in _default_engines()}
    opts = SearchOptions(engines=("leadocean",), count=2, country="de")
    body = dict(FILTERS, limit=2, country=["DE"])
    respond(httpx_mock, "people/search", body, [ROW, {"contact_data": ROW["contact_data"]}], 2)
    leads = await search_people(**TERMS, opts=opts)
    assert leads == [LEAD, PersonProfile("", "VP Sales", "Example", "", "", "leadocean", "")]
    respond(httpx_mock, "people/search", body, [ROW])

    async def empty(*args):
        return []

    monkeypatch.setattr(get_search_engine("duckduckgo"), "_search", empty)
    assert await search_people(
        **TERMS, opts=opts.with_updates(engines=("leadocean", "duckduckgo"))
    ) == [LEAD]


def test_search_json_receipt(httpx_mock: HTTPXMock, capsys):
    respond(httpx_mock, "people/search", {"q": "Example", "limit": 2}, [ROW, {}], 2)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["search", "Example", "--engines", "leadocean", "--count", "2", "--json"])
    assert exit_.value.code == 0
    output = json.loads(capsys.readouterr().out)
    (stat,) = output["engines"]
    assert stat["records_used"] == 2 and stat["results"] == 1 and stat["cost_units"] is None
    assert output["results"][0]["url"] == URL


@pytest.mark.parametrize("by", ["linkedin_url", "work_email"])
async def test_person(by, httpx_mock: HTTPXMock):
    email = "lead@example.org"
    identifier = {"linkedin_url": URL} if by == "linkedin_url" else {"email": email}
    contact = {
        "contact_current_experiences": [JOB, {"job_title": "Trustee"}],
        "contact_emails": [
            {"type": "personal", "email": "other@example.org", "status": "verified"},
            {"type": "work_other", "email": "old@example.org"},
            {"type": "work", "email": email, "status": "catch_all"},
        ],
        "contact_phones": [{"phone": "+12025550100"}, {"phone": "+12025550101"}],
    }
    respond(
        httpx_mock, "people/enrich", dict(identifier, reveal_email=True), {"contact_data": contact}
    )
    client = LeadOceanClient()
    result = await client.enrich_person(**{by: URL if by == "linkedin_url" else email})
    assert result == LeadOceanPerson(
        email, "catch_all", ("+12025550100", "+12025550101"), "Example", "VP Sales"
    )
    assert client.records_used == 1


async def test_no_work_address(httpx_mock: HTTPXMock):
    respond(
        httpx_mock,
        "people/enrich",
        dict(linkedin_url=URL, reveal_email=True),
        {
            "contact_data": {
                "contact_emails": [{"type": "personal", "email": "other@example.org"}],
                "email_status": "verified",
            }
        },
    )
    assert await LeadOceanClient().enrich_person(linkedin_url=URL) == LeadOceanPerson(
        "", "", (), "", ""
    )


async def test_companies(httpx_mock: HTTPXMock):
    filters = {"domain": ["example.org"]}
    company = {"company_data": {"company_domain": "example.org", "company_name": "Example"}}
    size = {"total": 1, "totalIsExact": True, "facets": {"industry": []}}
    respond(httpx_mock, "companies/count", filters, size, 0)
    respond(httpx_mock, "companies/search", dict(filters, limit=1), [company])
    respond(httpx_mock, "companies/enrich", {"domain": "example.org"}, company)
    client = LeadOceanClient()
    assert await client.count_companies(**filters) == size
    assert await client.search_companies(**filters, limit=1) == [company]
    assert await client.enrich_company("example.org") == company
    assert client.records_used == 2


async def test_pace_and_retry_across_clients(httpx_mock: HTTPXMock, clock):
    httpx_mock.add_response(status_code=429, headers={"Retry-After": "2"})
    for _ in range(2):
        respond(httpx_mock, "companies/count", {}, {"total": 0}, 0)
        await LeadOceanClient().count_companies()
    assert clock[0] == pytest.approx(2.2)


async def test_no_quota_or_http_error_retries(httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        status_code=429, headers={"X-Quota-State": "paced", "Retry-After": "60"}
    )
    httpx_mock.add_response(status_code=402)
    client = LeadOceanClient()
    with pytest.raises(RuntimeError, match="60s"):
        await client.count_companies()
    with pytest.raises(httpx.HTTPStatusError):
        await client.count_companies()
    assert client.records_used == 0


async def test_invalid_inputs_and_receipts(httpx_mock: HTTPXMock, monkeypatch):
    monkeypatch.delenv("LEADOCEAN_API_KEY")
    assert not get_search_engine("leadocean")().is_available()
    with pytest.raises(ValueError, match="LEADOCEAN_API_KEY"):
        LeadOceanClient()
    client = LeadOceanClient("test")
    with pytest.raises(ValueError):
        await client.search_people()
    with pytest.raises(ValueError):
        await client.enrich_person(linkedin_url=URL, work_email="lead@example.org")
    with pytest.raises(ValueError):
        await client.enrich_person(work_email="example@gmail.com")
    with pytest.raises(ValueError):
        await client.search_companies(limit=0)
    with pytest.raises(ValueError):
        await client.enrich_company("")
    respond(httpx_mock, "companies/count", {}, {"total": 1}, credits=True)
    with pytest.raises(ValueError, match="credits"):
        await client.count_companies()


async def test_bad_page_keeps_receipt(httpx_mock: HTTPXMock):
    respond(httpx_mock, "people/search", {"q": "Example", "limit": 1}, {}, 1)
    client = LeadOceanClient()
    with pytest.raises(ValueError, match="search data"):
        await client.search_people(query="Example", opts=SearchOptions(count=1))
    assert client.records_used == 1
