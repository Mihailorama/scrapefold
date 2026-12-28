import sys

import httpx
import pytest
from changedetectionio import content_fetchers
from changedetectionio.plugin_api import Non200ErrorCodeReceived, UrlFetchFailed

from scrapefold import ScrapeResult
from scrapefold.engines.impersonate import ImpersonateEngine
from scrapefold.engines.lightpanda import LightpandaEngine
from scrapefold.engines.requests import RequestsEngine

pytestmark = pytest.mark.asyncio
URL = "https://example.com/"
HTML = "<html><body><p>Example Domain</p></body></html>"


@pytest.fixture
def fetcher(monkeypatch):
    monkeypatch.setenv("CDIO_SCRAPEFOLD_ENGINES", "requests")
    return content_fetchers.get_fetcher_by_name("html_scrapefold")()


async def test_redirect_and_headers(fetcher, httpx_mock):
    httpx_mock.add_response(status_code=302, headers={"location": "/next"})
    httpx_mock.add_response(text=HTML, headers={"content-type": "text/html"})
    await fetcher.run(url=URL, timeout=7, request_headers={"Accept": "text/html"})
    request = httpx_mock.get_requests()[0]
    assert request.headers["accept"] == "text/html"
    assert request.extensions["timeout"]["read"] == 7
    assert fetcher.final_url == URL + "next"
    assert fetcher.get_last_status_code() == 200
    assert fetcher.get_all_headers()["content-type"] == "text/html"
    assert fetcher.content == HTML
    assert fetcher.raw_content == HTML.encode()


@pytest.mark.parametrize("fallback", [ImpersonateEngine, LightpandaEngine])
async def test_local_fallback(fetcher, monkeypatch, httpx_mock, fallback):
    if fallback is LightpandaEngine:
        monkeypatch.setenv("CDIO_SCRAPEFOLD_ENGINES", "requests, lightpanda")
    else:
        monkeypatch.delenv("CDIO_SCRAPEFOLD_ENGINES")
    httpx_mock.add_response(
        text="<html><script>load()</script></html>", headers={"content-type": "text/html"}
    )

    async def render(self, url, opts):
        return ScrapeResult(
            url,
            "Example Domain",
            "Example Domain",
            HTML,
            self.NAME,
            1,
            meta={"status_code": 200, "final_url": URL + "rendered"},
        )

    monkeypatch.setattr(fallback, "is_available", lambda self: True)
    monkeypatch.setattr(fallback, "_fetch", render)
    await fetcher.run(url=URL)
    assert fetcher.content == HTML
    assert fetcher.final_url == URL + "rendered"


@pytest.mark.parametrize("ignore", [False, True])
async def test_http_error(fetcher, httpx_mock, ignore):
    httpx_mock.add_response(status_code=403, text=HTML, headers={"content-type": "text/html"})
    if ignore:
        await fetcher.run(url=URL, ignore_status_codes=True)
        assert fetcher.content == HTML
    else:
        with pytest.raises(Non200ErrorCodeReceived) as exc:
            await fetcher.run(url=URL)
        assert exc.value.status_code == 403
    assert fetcher.get_last_status_code() == 403


@pytest.mark.parametrize("names", ["", "requests,", "requests,firecrawl", "auto"])
async def test_invalid_engine_list_fails_before_fetch(fetcher, monkeypatch, names, httpx_mock):
    monkeypatch.setenv("CDIO_SCRAPEFOLD_ENGINES", names)
    with pytest.raises(UrlFetchFailed, match="CDIO_SCRAPEFOLD_ENGINES"):
        await fetcher.run(url=URL)
    assert not httpx_mock.get_requests()


async def test_missing_dependency(fetcher, monkeypatch):
    monkeypatch.setitem(sys.modules, "scrapefold", None)
    assert not fetcher.is_ready()
    with pytest.raises(UrlFetchFailed, match="Install"):
        await fetcher.run(url=URL)


async def test_no_sensitive_browser_arguments(fetcher, monkeypatch):
    monkeypatch.setenv("CDIO_SCRAPEFOLD_ENGINES", "lightpanda")
    with pytest.raises(UrlFetchFailed, match="without headers"):
        await fetcher.run(url=URL, request_headers={"Cookie": "example"})


@pytest.mark.parametrize(
    ("content_type", "body", "reason"),
    [
        ("text/plain", "raw text", "no HTML"),
        ("text/html", "<html><script>load()</script></html>", "unrendered"),
    ],
)
async def test_unusable_content(fetcher, httpx_mock, content_type, body, reason):
    httpx_mock.add_response(text=body, headers={"content-type": content_type})
    with pytest.raises(UrlFetchFailed, match=reason):
        await fetcher.run(url=URL)


async def test_off_host_redirect_stops_fallback(fetcher, httpx_mock):
    httpx_mock.add_response(status_code=302, headers={"location": "https://example.org/"})
    with pytest.raises(UrlFetchFailed, match="another host"):
        await fetcher.run(url=URL)
    assert len(httpx_mock.get_requests()) == 1


async def test_missing_status_is_not_success(fetcher, monkeypatch):
    async def no_status(self, url, opts):
        return ScrapeResult(url, "Example Domain", "Example Domain", HTML, self.NAME, 1)

    monkeypatch.setattr(RequestsEngine, "_fetch", no_status)
    with pytest.raises(UrlFetchFailed, match="no HTTP status"):
        await fetcher.run(url=URL)


async def test_proxy_is_never_silently_dropped(fetcher, monkeypatch):
    monkeypatch.setattr(RequestsEngine, "SUPPORTED_OPTIONS", frozenset())
    proxied = type(fetcher)(proxy_override="http://proxy.invalid")
    with pytest.raises(UrlFetchFailed, match="watch proxy"):
        await proxied.run(url=URL)


async def test_transport_error_omits_request_details(fetcher, httpx_mock):
    httpx_mock.add_exception(httpx.ConnectError("private request details"))
    with pytest.raises(UrlFetchFailed, match=r"requests .*ConnectError") as exc:
        await fetcher.run(url=URL)
    assert "private request details" not in str(exc.value)
