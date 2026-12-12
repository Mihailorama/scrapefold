"""find_places against a fake Google Maps: a grid of businesses, each search
returns at most 120 of those inside the requested map square, 20 per page."""

from __future__ import annotations

import math
from typing import Any

import pytest

from enrichfold.search import find_places
from enrichfold.search.engines.base import SearchEngineError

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
            and abs(p["gps_coordinates"]["longitude"] - lng)
            * 111_320
            * math.cos(math.radians(lat))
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
    result = await find_places(
        "cafe", *CENTRE, 400, provider="serpapi", max_requests=10, call=maps
    )
    assert len(maps.calls) == 1 and len(result.places) == 9


async def test_budget_stops_and_marks_truncated() -> None:
    maps = FakeMaps(grid(21, 50))
    result = await find_places(
        "cafe", *CENTRE, 400, provider="serpapi", max_requests=3, call=maps
    )
    assert result.requests == 3 and len(maps.calls) == 3
    assert result.truncated is True


async def test_serpapi_error_raises_no_results_is_empty() -> None:
    async def error(params: dict[str, Any]) -> dict[str, Any]:
        return {"error": "Invalid API key"}

    with pytest.raises(SearchEngineError, match="Invalid API key"):
        await find_places(
            "cafe", *CENTRE, 400, provider="serpapi", max_requests=5, call=error
        )

    async def empty(params: dict[str, Any]) -> dict[str, Any]:
        return {"error": "Google hasn't returned any results for this query."}

    result = await find_places(
        "cafe", *CENTRE, 400, provider="serpapi", max_requests=5, call=empty
    )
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
    assert (
        result.places[0].source_url
        == "https://maps.google.com/?cid=13887836097587514420"
    )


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
