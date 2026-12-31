"""Google Maps places inside a circle (ENRICHFOLD-41).

Each page costs one request. The keyless Google web route and the paid
ScrapingDog and SerpAPI routes share the same tile search and CID deduplication.
The tile-splitting idea comes from userisaziz/google-maps-leads-scraper (MIT).
For emails and company IDs, pass each website to enrichfold.contacts.contacts_for.
"""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from enrichfold.search.engines.base import SearchEngineError, check_response
from enrichfold.search.places_google import google_params, google_results

logger = logging.getLogger(__name__)

# provider -> endpoint, query key, offset key, results key, fixed params, key envs
PROVIDERS: dict[str, tuple[str, str, str, str, dict[str, str], tuple[str, ...]]] = {
    "google": ("https://maps.google.com/search", "q", "start", "local_results", {}, ()),
    "scrapingdog": (
        "https://api.scrapingdog.com/google_maps",
        "query",
        "page",
        "search_results",
        {"type": "search"},
        ("SCRAPINGDOG_API_KEY",),
    ),
    "serpapi": (
        "https://serpapi.com/search",
        "q",
        "start",
        "local_results",
        {"engine": "google_maps", "type": "search"},
        ("SERPAPI_API_KEY", "SERAPI_API_KEY"),
    ),
}
PAGE_SIZE = 20
MAX_START = 100  # SerpAPI's recommended maximum offset: page six

Call = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class Place:
    name: str
    source_url: str
    """The place on Google Maps, the source of every field below."""
    address: str = ""
    phone: str = ""
    website: str = ""
    category: str = ""
    rating: float | None = None
    reviews: int | None = None
    latitude: float | None = None
    longitude: float | None = None
    place_id: str = ""
    cid: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PlacesResult:
    places: tuple[Place, ...]
    requests: int
    truncated: bool
    """True if the budget, depth limit or single browser view limited coverage."""


def _distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    )
    return 2 * 6_371_000 * math.asin(math.sqrt(a))


def _in_square(lat: float, lng: float, clat: float, clng: float, side: float) -> bool:
    half = side / 2 * 1.1  # 10% slack: map squares are not exact
    return (
        abs(lat - clat) * 111_320 <= half
        and abs(lng - clng) * 111_320 * max(math.cos(math.radians(clat)), 1e-6) <= half
    )


def _place(item: dict[str, Any]) -> Place | None:
    cid = str(item.get("data_cid") or "")
    if cid.lstrip("-").isdigit() and int(cid) < 0:
        cid = str(int(cid) + 2**64)  # ScrapingDog sends the CID as a signed int64
    gps = item.get("gps_coordinates") or {}
    if not cid or not item.get("title"):
        return None
    return Place(
        name=item["title"],
        source_url=f"https://maps.google.com/?cid={cid}",
        address=item.get("address") or "",
        phone=item.get("phone") or "",
        website=item.get("website") or "",
        category=item.get("type") or "",
        rating=item.get("rating"),
        reviews=item.get("reviews") if isinstance(item.get("reviews"), int) else None,
        latitude=gps.get("latitude"),
        longitude=gps.get("longitude"),
        place_id=item.get("place_id") or "",
        cid=cid,
        raw=item,
    )


async def find_places(
    query: str,
    latitude: float,
    longitude: float,
    radius_m: float,
    *,
    provider: str,
    max_requests: int,
    max_depth: int = 4,
    language: str | None = None,
    api_key: str | None = None,
    call: Call | None = None,
    timeout_s: float = 60.0,
) -> PlacesResult:
    """Places matching ``query`` within ``radius_m`` of the centre.

    ``provider`` is ``"google"``, ``"scrapingdog"`` or ``"serpapi"``. ``call(params)`` can
    replace the HTTP request (tests, own transport); it gets the provider's
    query parameters without the key and returns the JSON. For Google, it
    takes q, ll, start and optional hl, and returns normalized local_results.
    If Google fails, a single browser view can supplement the results.
    """
    if provider not in PROVIDERS:
        raise ValueError(f"provider must be one of {sorted(PROVIDERS)}")
    if max_requests < 1:
        raise ValueError("max_requests must be at least 1")
    endpoint, q_key, offset_key, results_key, fixed, envs = PROVIDERS[provider]
    name = f"{provider}_maps"
    google = provider == "google"
    key = api_key or next((os.environ[e] for e in envs if os.getenv(e)), None)
    if envs and call is None and not key:
        raise SearchEngineError(name, f"{envs[0]} is not set")

    async def http(params: dict[str, Any]) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            if google:
                # The default HTTP client label gets ratings without counts.
                client.headers["User-Agent"] = "Mozilla/5.0 (compatible; enrichfold)"
                web_params = google_params(params)
                try:
                    response = await client.get(endpoint, params=web_params)
                except httpx.TransportError:  # one lost connection must not end a long search
                    response = await client.get(endpoint, params=web_params)
                return google_results(response)
            response = await client.get(endpoint, params={**params, "api_key": key})
        check_response(response)
        return response.json()

    send = call or http
    max_start = 180 if google else MAX_START  # Google still serves page ten, then a metadata row
    found: dict[str, Place] = {}
    requests = 0
    truncated = False

    async def browser_fallback(exc: Exception) -> PlacesResult:
        from enrichfold.search.places_browser import find_places_browser

        reason = (
            exc.message if isinstance(exc, SearchEngineError) else str(exc) or type(exc).__name__
        )
        logger.warning("Google Maps failed (%s), switching to browser", reason)
        remaining = max_requests - requests
        try:
            view = await find_places_browser(
                query,
                latitude,
                longitude,
                radius_m,
                language=language or "en",
                timeout_s=timeout_s,
                details=remaining > 0,
                max_places=min(120, remaining or 120),
            )
        except Exception as browser_exc:
            browser_reason = str(browser_exc).split("\n", 1)[0] or type(browser_exc).__name__
            if found:
                logger.warning("Browser failed (%s), returning partial results", browser_reason)
                return PlacesResult(tuple(found.values()), requests, True)
            raise SearchEngineError(
                name, f"{reason}. Browser failed: {browser_reason}"
            ) from browser_exc
        for hit in view.places:
            found.setdefault(hit.cid, hit)
        return PlacesResult(tuple(found.values()), requests + view.requests, True)

    # (centre lat, centre lng, side in metres, depth); the root square holds the circle.
    tiles = [(latitude, longitude, 2 * radius_m, 0)]
    while tiles:
        lat, lng, side, depth = tiles.pop(0)
        if _distance_m(latitude, longitude, lat, lng) > radius_m + side * 0.71:
            continue  # the tile lies outside the circle
        full = False
        for start in range(0, max_start + 1, PAGE_SIZE):
            if requests >= max_requests:
                return PlacesResult(tuple(found.values()), requests, True)
            params: dict[str, Any] = {
                **fixed,
                q_key: query,
                "ll": f"@{lat:.7f},{lng:.7f},{max(1, round(side))}m",
                offset_key: start,
            }
            if language:
                params["language" if provider == "scrapingdog" else "hl"] = language
            requests += 1
            try:
                data = await send(params)
                if google and (data.get("error") or not isinstance(data.get(results_key), list)):
                    raise SearchEngineError(name, str(data.get("error") or "invalid results")[:200])
            except Exception as exc:
                if not google:
                    raise SearchEngineError(name, str(exc)) from exc
                return await browser_fallback(exc)
            if data.get("error"):
                if "hasn't returned any results" in str(data["error"]):
                    data = {}
                else:
                    raise SearchEngineError(name, str(data["error"])[:200])
            page = [i for i in data.get(results_key) or [] if isinstance(i, dict)]
            outside = 0  # Maps fills a page from outside the tile once it runs out
            for item in page:
                place = _place(item)
                if not place or place.latitude is None or place.longitude is None:
                    continue
                if not _in_square(place.latitude, place.longitude, lat, lng, side):
                    outside += 1
                if _distance_m(latitude, longitude, place.latitude, place.longitude) <= radius_m:
                    found.setdefault(place.cid, place)
            # Google can bring nearby places back after several distant pages.
            # Use the first page for locality, and split only after six full pages.
            if not google or start == 0:
                full = outside * 2 <= len(page)
            if len(page) < PAGE_SIZE:
                full = google and full and start > MAX_START
                break
            if not google and not full:
                break
        if full:
            if depth >= max_depth:
                truncated = True
                continue
            # Split into four: quadrant centres a quarter-side away.
            dlat = side / 4 / 111_320
            dlng = side / 4 / (111_320 * max(math.cos(math.radians(lat)), 1e-6))
            tiles += [
                (lat + sy * dlat, lng + sx * dlng, side / 2, depth + 1)
                for sy in (1, -1)
                for sx in (-1, 1)
            ]
    return PlacesResult(tuple(found.values()), requests, truncated)


__all__ = ["Place", "PlacesResult", "find_places"]
