"""Small channels.list fixtures based on https://developers.google.com/youtube/v3/docs/channels."""

import pytest
from pytest_httpx import HTTPXMock

from scrapefold import Policy, ScrapeOptions, scrape
from scrapefold.engines.base import EngineError
from scrapefold.engines.youtube_data import YouTubeDataEngine

_IDS = ["UC" + str(i).zfill(22) for i in range(51)]
_URL = "https://www.youtube.com/channel/" + _IDS[0]
_FREE = ScrapeOptions(extra={"policy": Policy(paid_allowed=False)})


def _item(index: int, hidden: bool = False) -> dict:
    return {
        "id": _IDS[index],
        "statistics": {
            "subscriberCount": str(index),
            "hiddenSubscriberCount": hidden,
            "videoCount": "10",
        },
    }


async def test_key_and_handle(httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    assert not YouTubeDataEngine().is_available()
    monkeypatch.setenv("YOUTUBE_API_KEY", "fixture")
    snippet = {
        "customUrl": "@Club",
        "title": "Club",
        "description": "Our channel",
        "thumbnails": {"high": {"url": "https://example.org/club"}},
    }
    httpx_mock.add_response(json={"items": [{**_item(1), "snippet": snippet}]})
    res = await scrape("https://youtube.com/@club", _FREE)
    assert res.engine == "youtube_data" and res.cost_usd == 0
    assert (res.social.handle, res.social.followers) == ("club", 1)
    p = res.social
    assert (p.name, p.bio, p.avatar_url) == ("Club", "Our channel", "https://example.org/club")
    assert p.posts_count == 10 and p.url == "https://www.youtube.com/channel/" + _IDS[1]
    assert p.verified is p.following is p.like_count is None
    assert res.social.followers_as_of in res.text and _IDS[1] in res.social.followers_source
    req = httpx_mock.get_request()
    assert req and req.headers["x-goog-api-key"] == "fixture"
    assert "fixture" not in str(req.url) + res.text
    assert req.url.params["forHandle"] == "@club" and "id" not in req.url.params
    assert req.url.params["part"] == "statistics,snippet"


async def test_50_ids_one_request_in_input_order(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"items": [_item(i) for i in reversed(range(50))]})
    ids = ",".join(_IDS[:50])
    res = await YouTubeDataEngine("fixture").scrape(ids, ScrapeOptions(timeout_s=4))
    assert [(p.handle, p.followers) for p in res.social] == list(
        zip(_IDS[:50], range(50), strict=True)
    )
    req = httpx_mock.get_request()
    assert req and req.url.params["part"] == "statistics,snippet"
    assert req.url.params["id"] == ids and req.url.params["maxResults"] == "50"
    assert "thumbnails" in req.url.params["fields"] and "forHandle" not in req.url.params
    assert req.extensions["timeout"]["read"] == 4


@pytest.mark.parametrize(
    ("target", "items"),
    [
        (_URL, []),
        (_URL, [_item(1)]),
        (_URL, [_item(0, True)]),
        (_URL, [{"id": _IDS[0], "statistics": {"hiddenSubscriberCount": False}}]),
        (",".join(_IDS[:2]), [_item(0), _item(0)]),
        ("@club", [_item(0)]),
        ("@club", [{**_item(0), "snippet": {"customUrl": "@other"}}]),
    ],
)
async def test_reject_unverified_counts(httpx_mock: HTTPXMock, target: str, items: list) -> None:
    httpx_mock.add_response(json={"items": items})
    with pytest.raises(EngineError):
        await YouTubeDataEngine("fixture").scrape(target)


async def test_limits_and_errors(httpx_mock: HTTPXMock) -> None:
    engine = YouTubeDataEngine("fixture")
    with pytest.raises(EngineError):
        await engine.scrape(",".join(_IDS))
    httpx_mock.add_response(status_code=403)
    with pytest.raises(EngineError) as error:
        await engine.scrape(_URL)
    assert error.value.status_code == 403 and "fixture" not in str(error.value)
