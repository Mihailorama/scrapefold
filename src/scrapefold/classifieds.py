"""Russian listing pages to item cards (SCRAPEFOLD-69)."""

from __future__ import annotations

from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from scrapefold._host_utils import same_host
from scrapefold.ladders import classify_url
from scrapefold.options import ScrapeOptions

_CARD = (
    '[data-marker="item"], [data-name="CardComponent"], [data-name="OfferCard"], '
    '.ListingItem, [data-test-component="ProductCard"], [itemtype$="/Product"]'
)
_FIELDS = {
    "title": '[data-marker="item-title"], [data-mark="OfferTitle"], [data-mark="OfferSubtitle"], .ListingItemTitle__link, [data-test-component="ProductName"], [itemprop="name"]',
    "price": '[itemprop="price"], [data-marker="item-price"], [data-mark="MainPrice"], .ListingItemPrice__content, [data-test-component="Price"]',
    "location": '[data-marker="item-location"], [data-name="GeoLabel"], [data-name="Geo"], .MetroListPlace__regionName, [data-test-component="ProductLocation"], [itemprop="address"]',
    "seller": '[data-marker="seller-info/name"], [data-marker="item-ownerInfo"], [data-name="AgentName"], [data-name="Agent"], .ListingItem__dealer, [data-test-component="UserName"], [itemprop="seller"]',
    "date": 'time, [data-marker="item-date"], [data-name="TimeLabel"], .ListingItem__date, [data-test-component="ProductDate"], [itemprop="datePosted"]',
}


def _value(node: Tag | None) -> str | None:
    if node is None:
        return None
    return (
        str(node.get("content") or node.get("datetime") or node.get_text(" ", strip=True)).strip()
        or None
    )


def _link(base: str, tag: Tag | None) -> str | None:
    if tag is None or not tag.get("href"):
        return None
    url = urljoin(base, str(tag["href"])).split("#")[0]
    if not same_host(url, base, False):
        return None
    return url


def parse_listing(url: str, html: str) -> tuple[list[dict[str, str | None]], str | None]:
    soup = BeautifulSoup(html, "html.parser")
    cards = []
    for node in soup.select(_CARD):
        anchor = (
            node
            if node.name == "a"
            else node.select_one(
                'a[data-marker="item-title"], a.ListingItemTitle__link, a[itemprop="url"]'
            )
            or node.select_one("a[href]")
        )
        link = _link(url, anchor)
        if not link:
            continue
        card = {key: _value(node.select_one(selector)) for key, selector in _FIELDS.items()}
        card["title"] = card["title"] or _value(anchor)
        if card["title"]:
            cards.append(dict(card, url=link))
    more = soup.select_one(
        'a[rel~="next"], link[rel~="next"], a[data-marker="pagination-button/nextPage"], a[data-name="PaginationNext"], a.ListingPagination__next, a[aria-label="Следующая страница"]'
    )
    return cards, _link(url, more)


async def classifieds(
    url: str, pages: int = 1, opts: ScrapeOptions | None = None
) -> list[dict[str, str | None]]:
    """Follow same-host next links up to pages. Keep the first card for each URL."""
    from scrapefold import scrape

    if classify_url(url) != "classifieds" or pages < 1:
        raise ValueError(
            "Expected an Avito, Cian, Auto.ru or Youla listing and a positive page count"
        )
    opts = opts or ScrapeOptions()
    opts = opts.with_updates(
        extra={
            **opts.extra,
            "classifieds_listing": True,
            "same_host_redirect_scope": {"root": url},
        }
    )
    cards: dict[str, dict[str, str | None]] = {}
    seen = set()
    for _ in range(pages):
        seen.add(url)
        result = await scrape(url, opts)
        if not isinstance(result.json, dict) or not result.json.get("items"):
            raise ValueError("No classified cards found")
        for card in result.json["items"]:
            cards.setdefault(card["url"], card)
        more = result.json["next"]
        if not more or more in seen:
            break
        url = more
    return list(cards.values())
