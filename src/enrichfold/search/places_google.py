"""Google Maps web search (ENRICHFOLD-41).

Request format and field positions from gosom/google-maps-scraper (MIT).
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from enrichfold.search.engines.base import SearchEngineError


def google_params(params: dict[str, Any]) -> dict[str, str]:
    lat, lng, side = params["ll"][1:-1].split(",")
    return {
        "tbm": "map",
        "authuser": "0",
        "hl": params.get("hl", "en"),
        "q": params["q"],
        "pb": (
            f"!4m12!1m3!1d{side}!2d{lng}!3d{lat}!2m3!1f0!2f0!3f0!3m2!1i600!2i800"
            f"!4f15.0!7i20!8i{params['start']}!10b1!12m22!1m3!18b1!30b1!34e1"
            "!2m3!5m1!6e2!20e3!4b0!10b1!12b1!13b1!16b1!17m1!3e1!20m3!5e2!6b1"
            "!14b1!46m1!1b0!96b1!19m4!2m3!1i360!2i120!4i8"
        ),
    }


def _at(value: Any, *path: int) -> Any:
    for index in path:
        if not isinstance(value, list) or index >= len(value):
            return None
        value = value[index]
    return value


def _item(row: Any) -> dict[str, Any]:
    place = _at(row, 14)
    name = _at(place, 11)
    fid = _at(place, 10)
    lat, lng = _at(place, 9, 2), _at(place, 9, 3)
    if not (
        isinstance(name, str)
        and name
        and isinstance(fid, str)
        and re.fullmatch(r"0x[0-9a-f]{1,16}:0x[0-9a-f]{1,16}", fid, re.I)
        and isinstance(lat, (float, int))
        and -90 <= lat <= 90
        and isinstance(lng, (float, int))
        and -180 <= lng <= 180
    ):
        raise SearchEngineError("google_maps", "unexpected place structure")

    item = {
        "title": name,
        "data_cid": str(int(fid.split(":")[1], 16)),
        "gps_coordinates": {"latitude": lat, "longitude": lng},
        "place_id": _at(place, 78),
        "address": ", ".join(_at(place, 2) or []),
        "phone": _at(place, 178, 0, 0),
        "website": _at(place, 7, 0),
        "type": _at(place, 13, 0),
        "rating": _at(place, 4, 7),
        "reviews": _at(place, 4, 8),
    }
    if hours := _at(place, 203, 0) or _at(place, 34, 1):
        item["opening_hours"] = {
            day[0]: [slot[0] for slot in day[3]] if _at(day, 3) else day[1] for day in hours
        }
    if status := _at(place, 203, 1, 4, 0) or _at(place, 88, 0):
        item["business_status"] = status
    return item


def google_results(response: httpx.Response) -> dict[str, Any]:
    location = response.headers.get("location", "")
    if "/sorry/" in location:
        raise SearchEngineError("google_maps", "Google redirected to /sorry/ (CAPTCHA)")
    if "consent.google" in location or "consent.google" in response.text[:4096]:
        raise SearchEngineError("google_maps", "Google consent page")
    if response.status_code != 200:
        raise SearchEngineError("google_maps", f"HTTP {response.status_code}")
    try:
        data = json.loads(response.text.removeprefix(")]}'"))
    except ValueError as exc:
        raise SearchEngineError("google_maps", "non-JSON response") from exc

    rows = _at(data, 0, 1)
    if not isinstance(rows, list) or not rows:
        raise SearchEngineError("google_maps", "unexpected search results structure")
    # Lists start with metadata. An exact match occupies that slot instead.
    if _at(rows, 0, 14) is None:
        if len(rows) == 1 and _at(rows, 0, 18) != []:
            raise SearchEngineError("google_maps", "unrecognized empty results structure")
        rows = rows[1:]
    items: list[dict[str, Any]] = []
    error: Exception | None = None
    for row in rows:
        try:
            items.append(_item(row))
        except (SearchEngineError, TypeError, IndexError, KeyError) as exc:
            error = exc
            items.append({})  # keeps the page length, which decides whether to read the next page
    if error and not any(items):
        raise SearchEngineError("google_maps", "unexpected place structure") from error
    return {"local_results": items}
