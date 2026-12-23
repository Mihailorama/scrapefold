"""SCRAPEFOLD-23: page links are metadata, not permission to crawl off-host."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import pytest
from pytest_httpx import HTTPXMock

from scrapefold import ScrapeOptions, crawl_site, discover_urls
from scrapefold.cache import Cache, _result_from_dict
from scrapefold.crawler.sitemap import discover_urls as sitemap_discover_urls
from scrapefold.engines.base import EngineCapabilities, ScrapeEngine
from scrapefold.result import ScrapeResult


class _PageEngine(ScrapeEngine):
    NAME = "page"
    CAPABILITIES = EngineCapabilities(requires_api_key=False)
    SUPPORTED_OPTIONS = frozenset({"timeout_s"})

    def __init__(self, html: str | None, markdown: str = "Page content") -> None:
        super().__init__()
        self.html = html
        self.markdown = markdown

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        return ScrapeResult(url, "Page content", self.markdown, self.html, self.NAME, 0)


@pytest.mark.parametrize("external", [False, True])
async def test_absolute_links_use_document_base_and_keep_source_order(external: bool) -> None:
    html = """<base href="/docs/">
    <a href="item.pdf?lang=en#fees">PDF</a><a href="/docs/item.pdf?lang=en">Again</a>
    <a href="//other.example.org/price#table">External</a><a href="#here">Anchor</a>
    <a href="mailto:hello@example.com">Mail</a><a href="javascript:void(0)">JS</a>
    <a href="http://[invalid">Malformed</a><a href="https://example.com:bad/">Bad port</a>
    <a href="">Empty</a><a href="/about">About</a>"""
    result = await _PageEngine(html).scrape(
        "https://example.com/redirected/page", ScrapeOptions(include_external_links=external)
    )
    expected = ["https://example.com/docs/item.pdf?lang=en"]
    if external:
        expected.append("https://other.example.org/price")
    assert result.links == [*expected, "https://example.com/about"]


@pytest.mark.parametrize("base", ["javascript:void(0)", "http://[invalid"])
async def test_invalid_base_does_not_hide_relative_links(base: str) -> None:
    result = await _PageEngine(f'<base href="{base}"><a href="child">Child</a>').scrape(
        "https://example.com/docs/page"
    )
    assert result.links == ["https://example.com/docs/child"]


async def test_external_base_does_not_change_which_host_is_internal() -> None:
    engine = _PageEngine('<base href="https://other.example.org/"><a href="child">Child</a>')
    assert (await engine.scrape("https://example.com/")).links == []
    result = await engine.scrape("https://example.com/", ScrapeOptions(include_external_links=True))
    assert result.links == ["https://other.example.org/child"]


async def test_markdown_only_links_exclude_images_and_code() -> None:
    source = """[Child](child) [Outside](https://other.example.org/ "Title")
    ![Image](image.png) `[Code](code)`
    ```md
    [Example](example)
    ```
    [Child again](child#part)"""
    result = await _PageEngine(None, source).scrape(
        "https://example.com/docs/page", ScrapeOptions(include_external_links=True)
    )
    assert result.links == ["https://example.com/docs/child", "https://other.example.org/"]


async def test_links_can_be_disabled_without_changing_content() -> None:
    result = await _PageEngine('<a href="/about">About</a>').scrape(
        "https://example.com/", ScrapeOptions(include_links=False, include_external_links=True)
    )
    assert result.links == []
    assert result.text == "Page content"
    assert result.html == '<a href="/about">About</a>'


async def test_main_content_extraction_preserves_navigation_links() -> None:
    with patch("scrapefold.html_to_text.html_to_main_content", return_value=("Main", "Main")):
        result = await _PageEngine('<nav><a href="/about">About</a></nav>').scrape(
            "https://example.com/", ScrapeOptions(main_content=True)
        )
    assert result.text == "Main"
    assert result.links == ["https://example.com/about"]


async def test_cache_and_json_keep_links_and_accept_older_records(tmp_path: Path) -> None:
    result = await _PageEngine('<a href="/about">About</a>').scrape("https://example.com/")
    cache = Cache(tmp_path)
    await cache.set("links", result)
    cached = await cache.get("links")
    assert cached is not None
    assert cached.links == ["https://example.com/about"]
    payload = asdict(cached)
    assert payload.pop("links") == ["https://example.com/about"]
    assert _result_from_dict(payload).links == []


async def test_external_links_are_returned_without_being_crawled(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    assert discover_urls is sitemap_discover_urls
    root = "https://example.com/"
    child = root + "child"
    outside = "https://other.example.org/"
    html = f'<html><p>{"Content " * 50}</p><a href="/child">Child</a><a href="{outside}">Out</a></html>'
    for path in ["sitemap.xml", "robots.txt"]:
        httpx_mock.add_response(url=root + path, status_code=404)
    for url in [root, child]:
        httpx_mock.add_response(url=url, method="HEAD")
        httpx_mock.add_response(
            url=url,
            method="GET",
            text=html,
            headers={"content-type": "text/html"},
            is_reusable=True,
        )
    crawl = await crawl_site(
        root,
        ScrapeOptions(
            engines=("requests",),
            max_pages=2,
            max_depth=1,
            include_external_links=True,
            strip_boilerplate=False,
        ),
        output=tmp_path / "crawl.md",
    )
    assert [page.url for page in crawl.pages] == [root, child]
    assert all(outside in page.links for page in crawl.pages)
    assert all(request.url.host == "example.com" for request in httpx_mock.get_requests())
