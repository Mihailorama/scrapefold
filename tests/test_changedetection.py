import subprocess
import sys
from importlib.metadata import distribution
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from scrapefold import ScrapeResult
from scrapefold.engines.impersonate import ImpersonateEngine
from scrapefold.engines.lightpanda import LightpandaEngine
from scrapefold.engines.requests import RequestsEngine

URL = "https://example.com/"
HTML = "<html><body><p>Example Domain</p></body></html>"


class StatusError(Exception):
    def __init__(self, status_code, url, page_html=None):
        self.status_code = status_code


@pytest.fixture(scope="module")
def fetcher_class():
    api = SimpleNamespace(
        hookimpl=lambda func: func,
        Fetcher=SimpleNamespace,
        Non200ErrorCodeReceived=StatusError,
        UrlFetchFailed=RuntimeError,
    )
    entries = distribution("scrapefold").entry_points.select(group="changedetectionio")
    with patch.dict(sys.modules, {"changedetectionio": SimpleNamespace(plugin_api=api)}):
        plugin = entries["cdio_scrapefold"].load()
        name, cls = plugin.register_content_fetcher()
    assert name == "html_scrapefold"
    return cls


@pytest.fixture
def fetcher(monkeypatch, fetcher_class):
    monkeypatch.setenv("CDIO_SCRAPEFOLD_ENGINES", "requests")
    return fetcher_class()


def test_scrapefold_import_does_not_load_changedetection():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, scrapefold; assert 'changedetectionio' not in sys.modules",
        ],
        check=True,
    )


async def test_redirect_and_headers(fetcher, httpx_mock):
    httpx_mock.add_response(status_code=302, headers={"location": "/next"})
    httpx_mock.add_response(text=HTML, headers={"content-type": "text/html"})
    await fetcher.run(url=URL, timeout=7, request_headers={"Accept": "text/html"})
    request = httpx_mock.get_requests()[0]
    assert request.headers["accept"] == "text/html"
    assert request.extensions["timeout"]["read"] == 7
    assert fetcher.final_url == URL + "next"
    assert fetcher.get_last_status_code() == 200
    assert fetcher.headers["content-type"] == "text/html"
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
        with pytest.raises(StatusError) as exc:
            await fetcher.run(url=URL)
        assert exc.value.status_code == 403
    assert fetcher.get_last_status_code() == 403


@pytest.mark.parametrize("names", ["", "requests,", "requests,firecrawl", "auto"])
async def test_invalid_engine_list_fails_before_fetch(fetcher, monkeypatch, names, httpx_mock):
    monkeypatch.setenv("CDIO_SCRAPEFOLD_ENGINES", names)
    with pytest.raises(RuntimeError, match="CDIO_SCRAPEFOLD_ENGINES"):
        await fetcher.run(url=URL)
    assert not httpx_mock.get_requests()


async def test_missing_engine(fetcher, monkeypatch):
    monkeypatch.setenv("CDIO_SCRAPEFOLD_ENGINES", "impersonate")
    monkeypatch.setattr(ImpersonateEngine, "is_available", lambda self: False)
    with pytest.raises(RuntimeError, match="impersonate is not installed"):
        await fetcher.run(url=URL)


async def test_no_sensitive_browser_arguments(fetcher, monkeypatch):
    monkeypatch.setenv("CDIO_SCRAPEFOLD_ENGINES", "lightpanda")
    with pytest.raises(RuntimeError, match="without headers"):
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
    with pytest.raises(RuntimeError, match=reason):
        await fetcher.run(url=URL)


async def test_off_host_redirect_stops_fallback(fetcher, httpx_mock):
    httpx_mock.add_response(status_code=302, headers={"location": "https://example.org/"})
    with pytest.raises(RuntimeError, match="another host"):
        await fetcher.run(url=URL)
    assert len(httpx_mock.get_requests()) == 1


async def test_missing_status_is_not_success(fetcher, monkeypatch):
    async def no_status(self, url, opts):
        return ScrapeResult(url, "Example Domain", "Example Domain", HTML, self.NAME, 1)

    monkeypatch.setattr(RequestsEngine, "_fetch", no_status)
    with pytest.raises(RuntimeError, match="no HTTP status"):
        await fetcher.run(url=URL)


async def test_proxy_is_never_silently_dropped(fetcher, monkeypatch):
    monkeypatch.setattr(RequestsEngine, "SUPPORTED_OPTIONS", frozenset())
    proxied = type(fetcher)(proxy_override="http://proxy.invalid")
    with pytest.raises(RuntimeError, match="watch proxy"):
        await proxied.run(url=URL)


async def test_transport_error_omits_request_details(fetcher, httpx_mock):
    httpx_mock.add_exception(httpx.ConnectError("private request details"))
    with pytest.raises(RuntimeError, match=r"requests .*ConnectError") as exc:
        await fetcher.run(url=URL)
    assert "private request details" not in str(exc.value)
