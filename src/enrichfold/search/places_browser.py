"""Places from Google Maps through a real browser (Playwright), no API key (ENRICHFOLD-33).

Complements :func:`enrichfold.search.places.find_places`: free per request,
but slower (a few seconds per place with ``details=True``) and Google may show
a CAPTCHA or block the IP after heavy use; then it raises and you fall back to
the API route. It never tries to solve a CAPTCHA. The cookie screen is
answered with "Reject all".

One browser search covers one map view and stops at about 120 places, so keep
``radius_m`` small in dense areas or use the API route, which splits the area.
Returns the same :class:`Place` records (same ``cid``), so results from both
routes merge by ``cid``.

Needs ``pip install playwright`` and a Chromium (``playwright install
chromium``, or pass ``executable_path``).
"""

from __future__ import annotations

import asyncio
import math
import re
from dataclasses import replace
from typing import Any
from urllib.parse import quote, unquote

from enrichfold.search.engines.base import SearchEngineError
from enrichfold.search.places import Place, PlacesResult, _distance_m

_REJECT = re.compile(
    r"^(Reject all|Rechazar todo|Alle ablehnen|Tout refuser|Rifiuta tutto|Rejeitar tudo|"
    r"Отклонить все)$",
    re.IGNORECASE,
)
_HREF = re.compile(r"!1s0x[0-9a-f]+:0x([0-9a-f]+)!.*?!3d(-?[\d.]+)!4d(-?[\d.]+)", re.IGNORECASE)
_PLACE_ID = re.compile(r"!19s(ChIJ[\w-]+)")


_DETAILS_JS = """() => {
    const p = document.querySelector('div[role="main"]');
    const q = s => p.querySelector(s);
    const last = e => e ? e.innerText.trim().split('\\n').pop() : '';
    const phone = q('button[data-item-id^="phone:tel:"]');
    const web = q('a[data-item-id="authority"]');
    return {
      phone: phone ? phone.dataset.itemId.slice(10) : '',
      website: web ? web.href : '',
      address: last(q('button[data-item-id="address"]')),
      category: last(q('button[jsaction*="category"]')),
    };
}"""


def _zoom(latitude: float, radius_m: float, width_px: int) -> int:
    """Zoom at which the map view is about 2 * radius wide."""
    mpp = 2 * radius_m / width_px
    z = math.log2(156_543.03 * max(math.cos(math.radians(latitude)), 1e-6) / mpp)
    return max(3, min(21, int(z)))


def parse_place_href(href: str, name: str) -> Place | None:
    """CID, coordinates and place_id from a Maps ``/maps/place/`` link."""
    m = _HREF.search(href)
    if not m or not name:
        return None
    cid = str(int(m.group(1), 16))
    pid = _PLACE_ID.search(href)
    return Place(
        name=name,
        source_url=f"https://maps.google.com/?cid={cid}",
        latitude=float(m.group(2)),
        longitude=float(m.group(3)),
        place_id=pid.group(1) if pid else "",
        cid=cid,
    )


def _rating(label: str) -> tuple[float | None, int | None]:
    """ "4,9 estrellas 1.234 reseñas" -> (4.9, 1234)."""
    stars = re.search(r"\d(?:[.,\u066b]\d+)?", label)
    if not stars:
        return None, None
    rating = float(re.sub("[,\u066b]", ".", stars[0]))
    count = re.search(r"\d+(?:[.,'\u2019٬\s]\d{3})*", label[stars.end() :])
    return rating, int(re.sub(r"\D", "", count[0])) if count else None


async def find_places_browser(
    query: str,
    latitude: float,
    longitude: float,
    radius_m: float,
    *,
    max_places: int = 120,
    details: bool = True,
    tabs_n: int = 4,
    language: str = "en",
    headless: bool = True,
    executable_path: str | None = None,
    timeout_s: float = 30.0,
) -> PlacesResult:
    """Places matching ``query`` within ``radius_m``, read from maps.google.com.

    ``details=True`` opens each place to read phone, website, address and
    category; ``False`` returns name, coordinates, rating and Maps link only.
    ``tabs_n`` places are read in parallel. ``requests`` counts places opened.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise SearchEngineError("browser_maps", "pip install playwright") from exc

    width = 1280
    url = (
        f"https://www.google.com/maps/search/{quote(query)}/"
        f"@{latitude:.7f},{longitude:.7f},{_zoom(latitude, radius_m, width)}z?hl={language}"
    )
    found: dict[str, Place] = {}
    opened = 0
    truncated = False
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=headless, executable_path=executable_path)
        try:
            context = await browser.new_context(
                # Maps omits counts from the search data and labels for HeadlessChrome.
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    f"(KHTML, like Gecko) Chrome/{browser.version.split('.')[0]}.0.0.0 Safari/537.36"
                ),
                locale=language,
                viewport={"width": width, "height": 900},
            )
            context.set_default_timeout(timeout_s * 1000)
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded")
            if "consent." in page.url:
                await page.get_by_role("button", name=_REJECT).first.click()
                await page.wait_for_url(re.compile(r"/maps/"), wait_until="domcontentloaded")
            if "/sorry/" in page.url:
                raise SearchEngineError("browser_maps", "Google asked for a CAPTCHA")
            feed = page.locator('div[role="feed"]')
            try:
                await feed.wait_for()
            except Exception as exc:  # a single exact match opens the place directly
                raise SearchEngineError("browser_maps", "no results list on the page") from exc
            cards = feed.locator('a[href*="/maps/place/"]')
            count, still = 0, 0
            while still < 3:  # scroll until nothing new loads three times running
                await feed.evaluate("e => e.scrollBy(0, e.scrollHeight)")
                await page.wait_for_timeout(1500)
                new = await cards.count()
                still = still + 1 if new == count else 0
                count = new
                if count >= max_places:
                    truncated = True
                    break
            items = await cards.evaluate_all(
                """as => as.map(a => {
                    const card = a.parentElement;
                    const stars = card.querySelector('span[role="img"]');
                    return [a.href, a.getAttribute('aria-label') || '',
                            stars ? stars.getAttribute('aria-label') || '' : ''];
                })"""
            )
            places: list[tuple[Place, str, dict[str, Any]]] = []
            for href, name, stars in items[:max_places]:
                place = parse_place_href(unquote(href), name)
                if (
                    not place
                    or place.latitude is None
                    or place.longitude is None
                    or any(p.cid == place.cid for p, _, _ in places)
                ):
                    continue
                if _distance_m(latitude, longitude, place.latitude, place.longitude) > radius_m:
                    continue
                rating, reviews = _rating(stars)
                places.append((place, href, {"rating": rating, "reviews": reviews}))

            tabs: asyncio.Queue = asyncio.Queue()
            for _ in range(min(tabs_n, len(places)) if details else 0):
                tabs.put_nowait(await context.new_page())

            async def read(href: str, extra: dict[str, Any]) -> None:
                tab = await tabs.get()
                try:
                    await tab.goto(href + ("&" if "?" in href else "?") + f"hl={language}")
                    await tab.wait_for_selector('div[role="main"] [data-item-id]')
                    extra.update(await tab.evaluate(_DETAILS_JS))
                except Exception:
                    extra["details_error"] = True
                finally:
                    tabs.put_nowait(tab)

            if details:
                await asyncio.gather(*(read(h, e) for _, h, e in places))
                opened = len(places)
            for place, href, extra in places:
                found[place.cid] = replace(
                    place,
                    **{k: v for k, v in extra.items() if v and k in Place.__dataclass_fields__},
                    raw={"href": href, **extra},
                )
        finally:
            await browser.close()
    return PlacesResult(tuple(found.values()), opened, truncated)


__all__ = ["find_places_browser", "parse_place_href"]
