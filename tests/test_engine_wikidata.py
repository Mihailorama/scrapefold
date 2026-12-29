"""Offline P8687 bindings and free social ladder tests (SCRAPEFOLD-29)."""

import httpx
import pytest
from pytest_httpx import HTTPXMock

from scrapefold import AllEnginesFailed, Policy, ScrapeOptions, scrape
from scrapefold.engines.base import EngineError
from scrapefold.engines.wikidata import WikidataEngine
from scrapefold.ladders import flatten_ladder, get_ladder
from scrapefold.social import Profile, normalize_social

_FREE = ScrapeOptions(extra={"policy": Policy(paid_allowed=False)})
_ID = "UC" + "A" * 22


def _row(
    account: str = "club", day: str = "2022-01-03", count: str = "42", item: str = "Q1"
) -> dict:
    return {
        "item": {"value": "http://www.wikidata.org/entity/" + item},
        "requested": {"value": account},
        "account": {"value": account},
        "asOf": {"value": day + "T00:00:00Z"},
        "followers": {"value": count},
    }


@pytest.mark.parametrize(
    ("site", "url", "prop", "account"),
    [
        ("instagram", "https://www.instagram.com/club/", "P2003", "club"),
        ("facebook", "https://facebook.com/club", "P2013", "club"),
        ("twitter", "https://x.com/i/user/123", "P6552", "123"),
        ("tiktok", "https://www.tiktok.com/@club", "P7085", "club"),
        ("youtube", "https://www.youtube.com/channel/" + _ID, "P2397", _ID),
    ],
)
async def test_free_ladder(
    httpx_mock: HTTPXMock,
    monkeypatch: pytest.MonkeyPatch,
    site: str,
    url: str,
    prop: str,
    account: str,
) -> None:
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    if site == "tiktok":
        httpx_mock.add_response(url=url, status_code=429)
    first = {"tiktok": ("tiktok_public",), "youtube": ("youtube_data",)}.get(site, ())
    assert flatten_ladder(get_ladder(site))[: len(first) + 1] == (*first, "wikidata")
    httpx_mock.add_response(
        json={"results": {"bindings": [_row(account), _row(account, "2021-01-01", "83")]}}
    )
    result = await scrape(url, _FREE)
    assert result.engine == "wikidata" and result.cost_usd == 0
    p = result.social
    assert (p.platform, p.handle, p.followers) == (site, account, 42)
    assert p.followers_as_of == "2022-01-03" and p.followers_as_of in result.markdown
    assert p.followers_source == "https://www.wikidata.org/wiki/Q1#P8687"
    assert isinstance(result.json, dict) and result.json["followers_source"] == p.followers_source
    normalized = normalize_social(result.json, platform=site, kind="profile")
    assert isinstance(normalized, Profile) and normalized.followers_as_of == "2022-01-03"
    req = httpx_mock.get_requests()[-1]
    assert "scrapefold.com" in req.headers["user-agent"] and "cookie" not in req.headers
    query = req.url.params["query"]
    assert f'pq:{prop} "{account}"' in query
    assert "ps:P8687 ?followers ; pqv:P585" in query and "DeprecatedRank" in query


@pytest.mark.parametrize(
    ("url", "identifier", "link"),
    [
        ("https://twitter.com/club", "123", "ps:P2002 ?requested ; pq:P6552 ?account"),
        ("https://youtube.com/@club", _ID, "pq:P11245 ?requested ; ps:P2397 ?account"),
    ],
)
async def test_handles_need_an_explicit_link(
    httpx_mock: HTTPXMock, url: str, identifier: str, link: str
) -> None:
    row = _row()
    row["account"]["value"] = identifier
    httpx_mock.add_response(json={"results": {"bindings": [row]}})
    result = await WikidataEngine().scrape(url)
    assert result.social.handle == "club"
    req = httpx_mock.get_request()
    assert req and link in req.url.params["query"] and "pq:P582" in req.url.params["query"]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [_row("other")],
        [_row() | {"account": {"value": "other"}}],
        [_row(day="2099-01-01")],
        [_row(day="2020-02-31")],
        [_row(count="1.5")],
        [_row(), _row(item="Q2")],
        [_row(), _row(count="17")],
        [{k: v for k, v in _row().items() if k != "asOf"}],
    ],
)
async def test_fail_closed(httpx_mock: HTTPXMock, rows: list) -> None:
    httpx_mock.add_response(json={"results": {"bindings": rows}})
    with pytest.raises(EngineError):
        await WikidataEngine().scrape("P2003:club")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.tiktok.com/@club/video/1",
        "https://youtu.be/club",
        "https://youtube.com/watch?v=club",
        "https://notinstagram.com/club",
        "https://x.com/club/status/1",
        "https://facebook.com/profile.php?id=42",
        "https://instagram.com/p/1",
    ],
)
async def test_not_a_profile(url: str, httpx_mock: HTTPXMock) -> None:
    with pytest.raises(AllEnginesFailed):
        await scrape(url, _FREE)
    assert not httpx_mock.get_requests()


async def test_reject_untrusted_identifier(httpx_mock: HTTPXMock) -> None:
    with pytest.raises(EngineError):
        await WikidataEngine().scrape('P2003:club"')
    assert not httpx_mock.get_requests()


async def test_no_paid_fallback(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(status_code=500)
    with pytest.raises(AllEnginesFailed) as err:
        await scrape("https://instagram.com/club", _FREE)
    assert len(httpx_mock.get_requests()) == 1
    assert any("paid_not_allowed" in f for f in err.value.failures)


async def test_timeout(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_exception(httpx.ReadTimeout("timeout"))
    with pytest.raises(EngineError):
        await WikidataEngine().scrape("P2003:club", ScrapeOptions(timeout_s=3))
    req = httpx_mock.get_request()
    assert req and req.extensions["timeout"]["read"] == 3
