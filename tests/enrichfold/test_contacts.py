import pytest

from enrichfold.contacts import extract_contacts, site_contacts
from enrichfold.search.places_browser import _rating, _zoom, parse_place_href

HOME = """<html><body><script>var x="a@b.js";</script>
<a href="mailto:Info@Cafe.es?subject=hi">mail</a>
<a href="tel:+34 961 23 45 67">call</a>
<a href="https://www.instagram.com/cafe.vlc/">ig</a>
<a href="https://www.instagram.com/p/ABC123/">post</a>
<a href="https://facebook.com/sharer.php?u=x">share</a>
<a href="/aviso-legal">Aviso legal</a>
<a href="/p/42">Contacto</a>
<a href="https://other.com/contacto">elsewhere</a>
<img src="logo@2x.png">
<span data-cfemail="0f6c7b7d7b4f6c6e696a216a7c">[email protected]</span>
</body></html>"""
LEGAL = """<div><p>Razón social: CAFE VALENCIA, S.L.</p>
<p>CIF: B-12.345.678</p><p>Domicilio social: Calle Mayor 1, 46001 València</p>
<p>VAT number ES B12345678Carrer</p><p>Escríbenos a ventas [at] cafe [dot] es</p></div>"""


def test_extract_home_page():
    found, links = extract_contacts(HOME, "https://www.cafe.es/")
    got = {(c.kind, c.value) for c in found}
    assert ("email", "info@cafe.es") in got
    assert ("email", "ctrt@cafe.es") in got  # Cloudflare-obfuscated
    assert ("phone", "+34961234567") in got
    assert ("social", "https://www.instagram.com/cafe.vlc") in got
    assert not any("/p/" in v or "sharer" in v or v.endswith(".png") for _, v in got)
    assert links[:2] == ["https://www.cafe.es/aviso-legal", "https://www.cafe.es/p/42"]


def test_extract_legal_page():
    found, _ = extract_contacts(LEGAL, "https://www.cafe.es/aviso-legal")
    got = {(c.kind, c.label, c.value) for c in found}
    assert ("legal_name", "", "CAFE VALENCIA, S.L") in got
    assert ("company_id", "CIF", "B12345678") in got
    assert ("company_id", "VATNUMBER", "ESB12345678") in got  # trailing word cut off
    assert ("legal_address", "", "Calle Mayor 1, 46001 València") in got
    assert ("email", "", "ventas@cafe.es") in got


async def test_site_contacts_follows_hinted_same_site_pages():
    pages = {"https://www.cafe.es/": HOME, "https://www.cafe.es/aviso-legal": LEGAL}
    fetched = []

    async def fetch(url):
        fetched.append(url)
        if url not in pages:
            raise RuntimeError("404")
        return pages[url]

    contacts = await site_contacts("www.cafe.es/", fetch=fetch)
    assert "https://other.com/contacto" not in fetched
    by_value = {c.value: c for c in contacts}
    assert by_value["B12345678"].source_url == "https://www.cafe.es/aviso-legal"
    assert by_value["info@cafe.es"].source_url == "https://www.cafe.es/"


def test_parse_place_href_and_rating():
    href = (
        "https://www.google.com/maps/place/BLUA/data=!4m7!3m6!1s0xd604fcababfb8a1:"
        "0xad37acc1a61e355d!8m2!3d39.4754502!4d-0.3843269!16s%2Fg%2F11_0gyc1bm"
        "!19sChIJobi_uspPYA0RXTUepsGsN60?authuser=0"
    )
    place = parse_place_href(href, "BLUA")
    assert place.cid == str(0xAD37ACC1A61E355D)
    assert (place.latitude, place.longitude) == (39.4754502, -0.3843269)
    assert place.place_id == "ChIJobi_uspPYA0RXTUepsGsN60"
    assert parse_place_href("https://www.google.com/maps/search/x", "x") is None
    assert _rating("4,9 estrellas 1.234 reseñas") == (4.9, 1234)
    assert _rating("") == (None, None)
    assert 15 <= _zoom(39.47, 400, 1280) <= 17


@pytest.mark.parametrize("bad", ["filler@godaddy.com", "x@sentry.io", "a@2x.png"])
def test_junk_emails_dropped(bad):
    found, _ = extract_contacts(f"<p>{bad}</p>", "https://a.es/")
    assert not [c for c in found if c.kind == "email"]


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("4.8 stars", (4.8, None)),
        ("4,8 estrellas 232 reseñas", (4.8, 232)),
        ("4.8 stars, 1,234 reviews", (4.8, 1234)),
        ("4,8 Sterne 1.234 Rezensionen", (4.8, 1234)),
        ("4,8 étoiles 1\u202f234 avis", (4.8, 1234)),
        ("٤\u066b٨ نجوم \u0661٬٢٣٤ مراجعة", (4.8, 1234)),
    ],
)
def test_maps_rating_labels(label, expected):
    assert _rating(label) == expected
