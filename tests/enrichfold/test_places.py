"""find_places against a fake Google Maps: a grid of businesses, each search
returns at most 120 of those inside the requested map square, 20 per page."""

from __future__ import annotations

import json
import math
from typing import Any

import httpx
import pytest
from pytest_httpx import HTTPXMock

from enrichfold.search import Place, PlacesResult, find_places, places_browser
from enrichfold.search.engines.base import SearchEngineError
from enrichfold.search.places_google import google_results

CENTRE = (40.0, -3.0)


def grid(n: int, step_m: float) -> list[dict[str, Any]]:
    dlat = step_m / 111_320
    dlng = step_m / (111_320 * math.cos(math.radians(CENTRE[0])))
    half = n // 2
    return [
        {
            "title": f"Cafe {i}-{j}",
            "data_cid": f"{i}_{j}",
            "place_id": f"p{i}_{j}",
            "phone": "+34 600",
            "website": f"https://cafe{i}{j}.test",
            "type": "Cafe",
            "rating": 4.5,
            "reviews": 10,
            "gps_coordinates": {
                "latitude": CENTRE[0] + (i - half) * dlat,
                "longitude": CENTRE[1] + (j - half) * dlng,
            },
        }
        for i in range(n)
        for j in range(n)
    ]


class FakeMaps:
    def __init__(self, places: list[dict[str, Any]]) -> None:
        self.places = places
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(params)
        lat, lng, side = params["ll"][1:].split(",")
        lat, lng, half = float(lat), float(lng), float(side[:-1]) / 2
        inside = [
            p
            for p in self.places
            if abs(p["gps_coordinates"]["latitude"] - lat) * 111_320 <= half + 1
            and abs(p["gps_coordinates"]["longitude"] - lng) * 111_320 * math.cos(math.radians(lat))
            <= half + 1  # a metre of overlap, as real map squares have
        ][:120]
        start = params["start"]
        return {"local_results": inside[start : start + 20]}


async def test_dense_area_splits_tiles_and_finds_everything_in_the_circle() -> None:
    maps = FakeMaps(grid(21, 50))  # 441 places, 1 km square, more than one search holds
    result = await find_places(
        "cafe", *CENTRE, 400, provider="serpapi", max_requests=500, call=maps
    )

    in_circle = {
        p["data_cid"]
        for p in maps.places
        if math.dist(
            (
                (p["gps_coordinates"]["latitude"] - CENTRE[0]) * 111_320,
                (p["gps_coordinates"]["longitude"] - CENTRE[1])
                * 111_320
                * math.cos(math.radians(CENTRE[0])),
            ),
            (0, 0),
        )
        <= 400
    }
    assert result.truncated is False
    assert {p.cid for p in result.places} == in_circle
    assert len(maps.calls) > 6  # the root tile was full and split
    assert maps.calls[0]["ll"].endswith(",800m")
    place = next(p for p in result.places if p.cid == "10_10")
    assert place.source_url == "https://maps.google.com/?cid=10_10"
    assert (place.phone, place.website, place.rating) == (
        "+34 600",
        "https://cafe1010.test",
        4.5,
    )


async def test_sparse_area_is_one_request() -> None:
    maps = FakeMaps(grid(3, 50))
    result = await find_places("cafe", *CENTRE, 400, provider="serpapi", max_requests=10, call=maps)
    assert len(maps.calls) == 1 and len(result.places) == 9


async def test_budget_stops_and_marks_truncated() -> None:
    maps = FakeMaps(grid(21, 50))
    result = await find_places("cafe", *CENTRE, 400, provider="serpapi", max_requests=3, call=maps)
    assert result.requests == 3 and len(maps.calls) == 3
    assert result.truncated is True


async def test_serpapi_error_raises_no_results_is_empty() -> None:
    async def error(params: dict[str, Any]) -> dict[str, Any]:
        return {"error": "Invalid API key"}

    with pytest.raises(SearchEngineError, match="Invalid API key"):
        await find_places("cafe", *CENTRE, 400, provider="serpapi", max_requests=5, call=error)

    async def empty(params: dict[str, Any]) -> dict[str, Any]:
        return {"error": "Google hasn't returned any results for this query."}

    result = await find_places("cafe", *CENTRE, 400, provider="serpapi", max_requests=5, call=empty)
    assert result.places == () and result.requests == 1


async def test_scrapingdog_params_and_signed_cid() -> None:
    calls: list[dict[str, Any]] = []

    async def dog(params: dict[str, Any]) -> dict[str, Any]:
        calls.append(params)
        return {
            "search_results": [
                {
                    "title": "Culture Espresso",
                    "data_cid": "-4558907976122037196",
                    "gps_coordinates": {"latitude": CENTRE[0], "longitude": CENTRE[1]},
                }
            ]
        }

    result = await find_places(
        "cafe",
        *CENTRE,
        400,
        provider="scrapingdog",
        max_requests=5,
        language="es",
        call=dog,
    )
    assert calls == [
        {
            "type": "search",
            "query": "cafe",
            "ll": "@40.0000000,-3.0000000,800m",
            "page": 0,
            "language": "es",
        }
    ]
    assert result.places[0].source_url == "https://maps.google.com/?cid=13887836097587514420"


async def test_page_spilling_outside_the_tile_stops_paging() -> None:
    """Maps pads a page with far-away places when the area runs out."""
    near = grid(3, 50)
    far = [
        {
            **p,
            "data_cid": f"far{n}",
            "gps_coordinates": {"latitude": 41.0, "longitude": -3.0},
        }
        for n, p in enumerate(grid(5, 50))
    ]
    calls: list[dict[str, Any]] = []

    async def padded(params: dict[str, Any]) -> dict[str, Any]:
        calls.append(params)
        return {"local_results": (near + far)[:20]}

    result = await find_places(
        "cafe", *CENTRE, 400, provider="serpapi", max_requests=10, call=padded
    )
    assert len(calls) == 1 and len(result.places) == 9 and result.truncated is False


# Trimmed tbm=map responses. The empty query and past-end page both had
# a single metadata row ending in [] at index 18. All IDs are synthetic.
EMPTY_MAP = [["query", [[None] * 12 + [["a", "b"]] + [None] * 5 + [[]]]]]
CHANGED_MAP = [["query", [[None] * 10 + [["a", "b"]], [None] * 14 + [["moved"]]]]]


def map_row() -> list[Any]:
    business: list[Any] = [None] * 204
    business[2] = ["Street", "Town"]
    business[4] = [None] * 7 + [4.8, 232]
    business[7] = ["https://cafe.test"]
    business[9] = [None, None, *CENTRE]
    business[10] = "0x1:0xffffffffffffffff"
    business[11] = "Cafe"
    business[13] = ["Coffee shop"]
    business[78] = "ChIJtest"
    business[178] = [["+1 202 555 0100"]]
    business[203] = [
        [["Monday", 1, None, [["9-12"], ["14-18"]]]],
        [None] * 4 + [["Open"]],
    ]
    return [None] * 14 + [business]


async def test_google_web_request_and_fields(httpx_mock: HTTPXMock) -> None:
    data = [["query", [[None] * 10 + [["a", "b"]], map_row()]]]
    httpx_mock.add_response(text=")]}'\n" + json.dumps(data))
    result = await find_places(
        "cafe", *CENTRE, 400, provider="google", max_requests=2, language="es"
    )
    (request,) = httpx_mock.get_requests()
    params = request.url.params
    assert request.url.host == "maps.google.com" and "api_key" not in params
    assert "Mozilla" in request.headers["user-agent"]
    assert (params["q"], params["hl"], params["tbm"]) == ("cafe", "es", "map")
    assert "!1d800!2d-3.0000000!3d40.0000000!" in params["pb"]
    assert "!7i20!8i0!" in params["pb"]
    assert result.requests == 1 and not result.truncated
    (p,) = result.places
    assert (p.name, p.place_id, p.category) == ("Cafe", "ChIJtest", "Coffee shop")
    assert p.source_url == "https://maps.google.com/?cid=18446744073709551615"
    assert (p.latitude, p.longitude) == CENTRE
    assert (p.phone, p.website, p.address) == (
        "+1 202 555 0100",
        "https://cafe.test",
        "Street, Town",
    )
    assert (p.rating, p.reviews) == (4.8, 232)
    assert p.raw["opening_hours"] == {"Monday": ["9-12", "14-18"]}
    assert p.raw["business_status"] == "Open"


async def test_google_empty_and_single_exact_match(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json=EMPTY_MAP)
    httpx_mock.add_response(json=[["query", [map_row()]]])
    empty = await find_places("none", *CENTRE, 400, provider="google", max_requests=1)
    assert empty == PlacesResult((), 1, False)
    exact = await find_places("cafe", *CENTRE, 400, provider="google", max_requests=1)
    assert exact.places[0].name == "Cafe"


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx.Response(200, text="<form action='https://consent.google.com/'>"), "consent"),
        (httpx.Response(302, headers={"location": "https://www.google.com/sorry/"}), "/sorry/"),
        (httpx.Response(429), "HTTP 429"),
        (httpx.Response(200, text="not JSON"), "non-JSON"),
        (httpx.Response(200, json=CHANGED_MAP), "structure"),
        (httpx.Response(200, json=[["query", [[]]]]), "structure"),
        (httpx.Response(200, json=[["query", None]]), "structure"),
    ],
)
def test_google_unreadable_is_not_empty(response: httpx.Response, reason: str) -> None:
    with pytest.raises(SearchEngineError, match=reason):
        google_results(response)


async def test_google_keeps_paging_after_spill_and_splits_once() -> None:
    calls = []
    near = grid(5, 20)[:20]
    far = [{**p, "gps_coordinates": {"latitude": 41, "longitude": -3}} for p in near]

    async def maps(params: dict[str, Any]) -> dict[str, Any]:
        calls.append(params)
        if params["ll"].endswith(",400m"):
            return {"local_results": []}
        if params["start"] == 180:
            return {"local_results": [{**p, "data_cid": "late" + p["data_cid"]} for p in near]}
        return {"local_results": far if params["start"] else near}

    result = await find_places("cafe", *CENTRE, 400, provider="google", max_requests=14, call=maps)
    assert [p["start"] for p in calls] == [*range(0, 200, 20), 0, 0, 0, 0]
    assert len(result.places) == 40 and not result.truncated


async def test_google_fallback_keeps_partial_results(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    first = grid(5, 20)[:20]

    async def maps(params: dict[str, Any]) -> dict[str, Any]:
        if params["start"]:
            raise SearchEngineError("google_maps", "HTTP 429")
        return {"local_results": first}

    async def browser(*args: Any, **kwargs: Any) -> PlacesResult:
        assert args == ("cafe", *CENTRE, 400)
        assert kwargs["language"] == "es" and kwargs["max_places"] == 2
        duplicate = Place("duplicate", "", cid=first[0]["data_cid"])
        return PlacesResult((duplicate, Place("extra", "", cid="extra")), 2, False)

    monkeypatch.setattr(places_browser, "find_places_browser", browser)
    result = await find_places(
        "cafe", *CENTRE, 400, provider="google", max_requests=4, language="es", call=maps
    )
    assert result.requests == 4 and result.truncated
    assert len(result.places) == 21 and result.places[-1].cid == "extra"
    assert result.places[0].phone == first[0]["phone"]
    assert "switching to browser" in caplog.text


async def test_google_and_browser_failure(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def browser(*args: Any, **kwargs: Any) -> PlacesResult:
        assert not kwargs["details"]
        raise SearchEngineError("browser_maps", "pip install playwright")

    monkeypatch.setattr(places_browser, "find_places_browser", browser)
    httpx_mock.add_response(json=CHANGED_MAP)
    with pytest.raises(SearchEngineError, match=r"structure.*pip install playwright"):
        await find_places("cafe", *CENTRE, 400, provider="google", max_requests=1)
    assert len(httpx_mock.get_requests()) == 1


def test_google_places_cli_json(httpx_mock: HTTPXMock) -> None:
    from typer.testing import CliRunner

    from scrapefold.cli import app

    httpx_mock.add_response(json=[["query", [map_row()]]])
    args = ["places", "cafe", "--lat", "40", "--lng", "-3", "--radius-m", "400", "--json"]
    runner = CliRunner()
    assert runner.invoke(app, args).exit_code == 2
    result = runner.invoke(app, [*args, "--provider", "google"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["requests"] == 1 and not data["truncated"]
    assert data["places"][0]["raw"]["business_status"] == "Open"


async def test_google_bad_row_lost_connection_and_no_browser_keep_places(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def browser(*args: Any, **kwargs: Any) -> PlacesResult:
        raise SearchEngineError("browser_maps", "pip install playwright")

    monkeypatch.setattr(places_browser, "find_places_browser", browser)
    no_coordinates = map_row()
    no_coordinates[14][9] = None
    httpx_mock.add_exception(httpx.ReadTimeout("slow"))
    httpx_mock.add_response(json=[["query", [[None], *[map_row()] * 19, no_coordinates]]])
    httpx_mock.add_response(status_code=429)
    result = await find_places("cafe", *CENTRE, 400, provider="google", max_requests=5)
    assert [p.name for p in result.places] == ["Cafe"]
    assert result.requests == 2 and result.truncated
