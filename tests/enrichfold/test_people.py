"""Exercise search and fusion with an in-memory engine."""

from unittest.mock import AsyncMock

import pytest

from enrichfold.search import (
    PeopleSearchProvider,
    PersonProfile,
    SearchEngine,
    SearchHit,
    SearchOptions,
    engines,
    search_people,
)


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    class Stub(SearchEngine):
        NAME = "stub"
        REQUIRES_API_KEY = False
        _search = AsyncMock(return_value=[])

    monkeypatch.setattr(engines, "_REGISTRY", {"stub": lambda: Stub})
    return Stub._search


async def test_query_and_profile(stub: AsyncMock) -> None:
    snippet = "Experience: Previous Co · Location: Berlin, Germany · 500+ connections"
    stub.return_value = [
        SearchHit(
            url="https://de.linkedin.com/in/Ada-Lin/?trk=search#about",
            title="Ada Lin - Head of Sales - Acme Labs | LinkedIn",
            snippet=snippet,
        )
    ]
    opts = SearchOptions(engines=("stub",), count=3)
    provider: PeopleSearchProvider = search_people
    leads = await provider(
        role=" Head of Sales ", company="Acme Labs", location="Berlin", keywords="B2B SaaS", opts=opts
    )
    stub.assert_awaited_once_with(
        'site:linkedin.com/in "Head of Sales" "Acme Labs" "Berlin" B2B SaaS', opts
    )
    assert leads == [
        PersonProfile(
            name="Ada Lin",
            headline="Head of Sales",
            company="Acme Labs",
            location="Berlin, Germany",
            profile_url="https://www.linkedin.com/in/ada-lin",
            engine="stub",
            snippet=snippet,
        )
    ]


async def test_first_ranked_profile_wins_and_only_profile_urls_survive(stub: AsyncMock) -> None:
    stub.return_value = [
        SearchHit("http://linkedin.com/in/Zo%C3%AB-Lee/", "Zoë Lee - Engineer at Acme"),
        SearchHit("https://www.linkedin.com/in/zoë-lee?trk=abc", "Other title"),
        SearchHit("https://linkedin.com/company/acme", "Acme"),
        SearchHit("https://notlinkedin.com/in/lee", "Wrong host"),
        SearchHit("https://linkedin.com/in/dir/", "People directory"),
        SearchHit("https://linkedin.com/in/lee%2Fposts", "Encoded path"),
        SearchHit("https://linkedin.com/in/lee/posts", "Posts"),
        SearchHit("https://linkedin.com/in/lee-two", "Zoë Lee | LinkedIn"),
    ]
    first, second = await search_people(company="Acme")
    assert first.profile_url == "https://www.linkedin.com/in/zo%C3%AB-lee"
    assert (first.name, first.headline, first.company) == ("Zoë Lee", "Engineer", "Acme")
    assert second.profile_url == "https://www.linkedin.com/in/lee-two"
    assert second.name == first.name
    assert second.company == ""


async def test_snippet_fills_missing_details(stub: AsyncMock) -> None:
    stub.return_value = [
        SearchHit("https://linkedin.com/in/sam", "Sam Yu | LinkedIn", "CTO at North · Robotics"),
        SearchHit(
            "https://linkedin.com/in/lee",
            "LinkedIn",
            "Experience: South · View Lee Kim's profile on LinkedIn.",
        ),
        SearchHit("https://linkedin.com/in/jo", "Jo Ng \u2013 VP Sales", "VP at West · Sales"),
    ]
    sam, lee, jo = await search_people(location="London")
    assert (sam.headline, sam.company, sam.location) == ("CTO", "North", "")
    assert (lee.name, lee.company) == ("Lee Kim", "South")
    assert (jo.name, jo.headline, jo.company) == ("Jo Ng", "VP Sales", "West")


async def test_no_hits(stub: AsyncMock) -> None:
    assert await search_people(keywords="quantum optics") == []
    stub.assert_awaited_once_with("site:linkedin.com/in quantum optics", SearchOptions())


async def test_blank_query(stub: AsyncMock) -> None:
    with pytest.raises(ValueError, match="role"):
        await search_people(role="  ")
    stub.assert_not_awaited()
