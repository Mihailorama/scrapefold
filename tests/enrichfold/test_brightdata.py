import json

from enrichfold.search import SearchOptions
from enrichfold.search.engines.brightdata_search import BrightDataSearchEngine


async def test_brightdata_request_and_parse(httpx_mock):
    httpx_mock.add_response(
        url="https://api.brightdata.com/request",
        json={
            "organic": [
                {
                    "link": "https://a.es/",
                    "title": "A",
                    "description": "about a",
                    "rank": 1,
                },
                {"link": "https://www.google.com/goto?url=CAES", "title": "G"},
                {"link": "https://www.google.com/goto?url=BODY", "title": "B"},
                {
                    "link": "https://www.google.com/goto?url=DEAD",
                    "title": "H",
                    "display_link": "https://h.es",
                },
                {"title": "no link"},
            ]
        },
    )
    httpx_mock.add_response(
        url="https://www.google.com/goto?url=CAES",
        status_code=302,
        headers={"location": "https://g.es/page"},
    )
    httpx_mock.add_response(
        url="https://www.google.com/goto?url=BODY",
        text='<H1>302 Moved</H1><A HREF="https://b.es/x?a=1&amp;b=2">here</A>',
    )
    httpx_mock.add_response(url="https://www.google.com/goto?url=DEAD", status_code=404)
    engine = BrightDataSearchEngine(api_key="k", zone="serp_zone")
    hits = await engine.search(
        "padel club", SearchOptions(count=5, country="es", language="es")
    )
    assert [(h.url, h.title, h.engine) for h in hits] == [
        ("https://a.es/", "A", "brightdata"),
        ("https://g.es/page", "G", "brightdata"),
        ("https://b.es/x?a=1&b=2", "B", "brightdata"),
        ("https://www.google.com/goto?url=DEAD", "H", "brightdata"),
    ]
    request = httpx_mock.get_requests()[0]
    assert request.headers["Authorization"] == "Bearer k"
    body = json.loads(request.content)
    assert body["zone"] == "serp_zone" and body["format"] == "raw"
    assert body["url"] == (
        "https://www.google.com/search?q=padel+club&brd_json=1&gl=es&hl=es"
    )


def test_brightdata_needs_key_and_zone(monkeypatch):
    monkeypatch.setenv("BRIGHTDATA_API_KEY", "k")
    monkeypatch.delenv("BRIGHTDATA_SERP_ZONE", raising=False)
    assert not BrightDataSearchEngine().is_available()
    monkeypatch.setenv("BRIGHTDATA_SERP_ZONE", "z")
    assert BrightDataSearchEngine().is_available()
