"""Offline examples of listing markup and router behaviour."""

import json

import pytest
from typer.testing import CliRunner

from scrapefold import ScrapeOptions, ScrapeResult
from scrapefold.classifieds import parse_listing
from scrapefold.cli import app
from scrapefold.engines import _REGISTRY
from scrapefold.engines.base import EngineCapabilities, ScrapeEngine

URL = "https://www.avito.ru/moskva"
CARD = """<div data-marker="item"><a data-marker="item-title" href="/item/1">Квартира</a>
<meta itemprop="price" content="123"><span data-marker="item-location">Москва</span>
<div data-marker="seller-info/name">Агент</div><time datetime="2026-01-02"></time></div>"""


@pytest.mark.parametrize(
    ("site", "html"),
    [
        (
            "cian",
            '<article data-name="CardComponent"><a href="/item"><span data-mark="OfferTitle">Flat</span></a><span data-mark="MainPrice">123</span></article>',
        ),
        (
            "auto",
            '<div class="ListingItem"><a href="/item" class="ListingItemTitle__link">Car</a><div class="ListingItemPrice__content">123</div></div>',
        ),
        (
            "youla",
            '<a data-test-component="ProductCard" href="/item"><div data-test-component="ProductName">Bike</div><div data-test-component="Price">123</div></a>',
        ),
    ],
)
def test_cards(site: str, html: str) -> None:
    base = f"https://{site}.ru/"
    rows, more = parse_listing(base, html + '<a rel="next" href="//other.test/"></a>')
    assert more is None
    assert len(rows) == 1
    assert rows[0]["url"] == base + "item"
    assert rows[0]["seller"] is None
    assert rows[0]["price"] == "123"


@pytest.mark.parametrize("pages", [1, 3])
def test_cli_pagination(monkeypatch: pytest.MonkeyPatch, pages: int) -> None:
    calls = []

    class Listing(ScrapeEngine):
        NAME = "scrapling_stealth"
        CAPABILITIES = EngineCapabilities(requires_api_key=False)
        SUPPORTED_OPTIONS = frozenset({"country", "proxy", "extra"})

        async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
            calls.append((self.NAME, url, opts.country, opts.proxy))
            html = CARD + '<a rel="next" href="?p=2">Next</a>'
            if url.endswith("?p=2"):
                html += CARD.replace("/item/1", "/item/2")
            if self.NAME == "impersonate":
                html = "<js-challenge-loader></js-challenge-loader>"
            return ScrapeResult(
                url=url, html=html, text="", markdown="", engine=self.NAME, elapsed_ms=1
            )

    class Challenge(Listing):
        NAME = "impersonate"

    monkeypatch.setenv("SCRAPEFOLD_RU_PROXY", "http://exit.test")
    monkeypatch.setitem(_REGISTRY, "impersonate", lambda: Challenge)
    monkeypatch.setitem(_REGISTRY, "scrapling_stealth", lambda: Listing)
    result = CliRunner().invoke(app, ["classifieds", URL, "--pages", str(pages), "--json"])
    assert result.exit_code == 0, result.output
    items = json.loads(result.stdout)["items"]
    assert items[0] == {
        "title": "Квартира",
        "price": "123",
        "location": "Москва",
        "seller": "Агент",
        "date": "2026-01-02",
        "url": "https://www.avito.ru/item/1",
    }
    assert len(items) == min(pages, 2)
    assert calls == [
        (name, url, "ru", "http://exit.test")
        for url in [URL, URL + "?p=2"][:pages]
        for name in ("impersonate", "scrapling_stealth")
    ]


def test_reject_foreign_host() -> None:
    result = CliRunner().invoke(app, ["classifieds", "https://avito.ru.example.org/", "--json"])
    assert result.exit_code == 1
    assert "error" in json.loads(result.stdout)
