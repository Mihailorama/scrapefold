"""Tests for the scrapefold MCP server (scrapefold-mcp)."""

from __future__ import annotations

import importlib.util
from typing import Any

import pytest

from scrapefold import mcp_server
from scrapefold.result import ScrapeResult


async def _call(server: Any, name: str, args: dict[str, Any]) -> Any:
    """call_tool across mcp 1.x (content, structured) and 2.x (CallToolResult)."""
    out = await server.call_tool(name, args)
    if isinstance(out, tuple):
        return out[1]
    data = getattr(out, "structured_content", None)
    if data is None:
        data = out.structuredContent
    return data


requires_mcp = pytest.mark.skipif(
    importlib.util.find_spec("mcp") is None,
    reason="mcp extra not installed (pip install 'scrapefold[mcp]')",
)


# ---------------------------------------------------------------------------
# 1. main() exits 2 with an install hint when the mcp extra is missing
# ---------------------------------------------------------------------------


def test_main_exits_with_install_hint_when_mcp_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _raise() -> Any:
        raise ImportError("No module named 'mcp'")

    monkeypatch.setattr(mcp_server, "build_server", _raise)

    with pytest.raises(SystemExit) as excinfo:
        mcp_server.main()

    assert excinfo.value.code == 2
    assert 'pip install "scrapefold[mcp]"' in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 2. _result_payload drops bulky slots
# ---------------------------------------------------------------------------


def test_result_payload_drops_screenshot_and_oversized_html() -> None:
    result = ScrapeResult(
        url="https://example.com/",
        text="hello",
        markdown="# hello",
        html="x" * (mcp_server._MAX_HTML_CHARS + 1),
        engine="stub",
        elapsed_ms=1,
    )
    payload = mcp_server._result_payload(result)
    assert "screenshot_b64" not in payload
    assert payload["html"] is None
    assert payload["markdown"] == "# hello"


def test_result_payload_keeps_small_html() -> None:
    result = ScrapeResult(
        url="https://example.com/",
        text="hello",
        markdown="# hello",
        html="<p>hello</p>",
        engine="stub",
        elapsed_ms=1,
    )
    payload = mcp_server._result_payload(result)
    assert payload["html"] == "<p>hello</p>"


# ---------------------------------------------------------------------------
# 3. build_server registers exactly the six documented tools
# ---------------------------------------------------------------------------


@requires_mcp
async def test_build_server_registers_six_tools() -> None:
    server = mcp_server.build_server()
    tools = await server.list_tools()
    assert {t.name for t in tools} == {
        "scrape_url",
        "crawl_site",
        "list_engines",
        "classify_url",
        "search",
        "ask",
    }


# ---------------------------------------------------------------------------
# 4. scrape_url tool → ScrapeResult payload, engines forwarded
# ---------------------------------------------------------------------------


@requires_mcp
async def test_scrape_url_tool_returns_markdown_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def _fake_scrape(url: str, opts: Any = None) -> ScrapeResult:
        captured["url"] = url
        captured["engines"] = opts.engines
        captured["stealth"] = opts.stealth
        captured["mode"] = opts.mode
        return ScrapeResult(
            url=url,
            text="hello",
            markdown="# hello",
            html=None,
            engine="stub",
            elapsed_ms=3,
        )

    monkeypatch.setattr("scrapefold.scrape", _fake_scrape)

    server = mcp_server.build_server()
    structured = await _call(
        server,
        "scrape_url",
        {
            "url": "https://example.com/",
            "engines": "jina,firecrawl",
            "stealth": True,
            "mode": "fast",
        },
    )

    assert captured["url"] == "https://example.com/"
    assert captured["engines"] == ("jina", "firecrawl")
    assert captured["stealth"] is True
    assert captured["mode"] == "fast"
    assert structured["markdown"] == "# hello"
    assert structured["engine"] == "stub"


# ---------------------------------------------------------------------------
# 5. crawl_site tool → stitched markdown + page list
# ---------------------------------------------------------------------------


@requires_mcp
async def test_crawl_site_tool_returns_stitched_markdown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from scrapefold.crawler.result import CrawlResult

    stitched = tmp_path / "site.md"
    stitched.write_text("# stitched")

    pages = (
        ScrapeResult(
            url="https://example.com/a",
            text="A",
            markdown="# A",
            html=None,
            engine="stub",
            elapsed_ms=1,
        ),
    )

    async def _fake_crawl(url: str, opts: Any = None, **_kw: Any) -> CrawlResult:
        assert opts.max_pages == 5
        return CrawlResult(pages=pages, stitched_path=stitched, failures=("u:E:x",))

    monkeypatch.setattr("scrapefold.crawl_site", _fake_crawl)

    server = mcp_server.build_server()
    structured = await _call(server, "crawl_site", {"url": "https://example.com/", "max_pages": 5})

    assert structured["markdown"] == "# stitched"
    assert structured["pages"] == [{"url": "https://example.com/a", "engine": "stub"}]
    assert structured["failures"] == ["u:E:x"]


# ---------------------------------------------------------------------------
# 6. list_engines / classify_url tools
# ---------------------------------------------------------------------------


@requires_mcp
async def test_list_engines_tool() -> None:
    server = mcp_server.build_server()
    structured = await _call(server, "list_engines", {})
    names = structured["result"] if isinstance(structured, dict) else structured
    assert "requests" in names


@requires_mcp
async def test_classify_url_tool() -> None:
    server = mcp_server.build_server()
    structured = await _call(server, "classify_url", {"url": "https://www.linkedin.com/in/someone"})
    assert structured["site_class"] == "linkedin_profile"


# ---------------------------------------------------------------------------
# 7. scrape_url focus= trims the payload
# ---------------------------------------------------------------------------


@requires_mcp
async def test_scrape_url_focus_filters_markdown(monkeypatch: pytest.MonkeyPatch) -> None:
    long_md = "## Pricing\n\nThe plan costs 42 dollars.\n\n## Other\n\nUnrelated text here."

    async def _fake_scrape(url: str, opts: Any = None) -> ScrapeResult:
        return ScrapeResult(
            url=url,
            text="full text",
            markdown=long_md,
            html="<p>full html</p>",
            engine="stub",
            elapsed_ms=1,
        )

    monkeypatch.setattr("scrapefold.scrape", _fake_scrape)

    server = mcp_server.build_server()
    structured = await _call(
        server,
        "scrape_url",
        {"url": "https://example.com/", "focus": "price dollars cost"},
    )

    assert "42 dollars" in structured["markdown"]
    assert "Unrelated text" not in structured["markdown"]
    assert structured["text"] == ""
    assert structured["html"] is None
    assert structured["focus"] == "price dollars cost"


# ---------------------------------------------------------------------------
# 8. AllEnginesFailed → honest structured failure, not an exception blob
# ---------------------------------------------------------------------------


@requires_mcp
async def test_scrape_url_all_engines_failed_structured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scrapefold import AllEnginesFailed

    async def _raise(url: str, opts: Any = None) -> ScrapeResult:
        raise AllEnginesFailed(url, ["requests:403", "jina:timeout"])

    monkeypatch.setattr("scrapefold.scrape", _raise)

    server = mcp_server.build_server()
    structured = await _call(server, "scrape_url", {"url": "https://example.com/"})

    assert structured["error"] == "all engines failed"
    assert structured["failures"] == ["requests:403", "jina:timeout"]
    assert "markdown" not in structured


# ---------------------------------------------------------------------------
# 9. Token budget — tool definitions stay tight (the hound lesson)
# ---------------------------------------------------------------------------

_TOKEN_BUDGET = 1200
"""Rough-estimate token ceiling (chars/4) for all tool defs + instructions.

If this fails, a tool description got bloated — trim it rather than raising
the budget."""


@requires_mcp
async def test_tool_definitions_within_token_budget() -> None:
    import json as _json

    server = mcp_server.build_server()
    tools = await server.list_tools()
    blob = _json.dumps([t.model_dump(exclude_none=True) for t in tools]) + mcp_server._INSTRUCTIONS
    estimated_tokens = len(blob) // 4
    assert estimated_tokens <= _TOKEN_BUDGET, (
        f"tool definitions estimate {estimated_tokens} tokens > budget {_TOKEN_BUDGET}"
    )


@requires_mcp
async def test_search_and_ask_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock

    from enrichfold.search import AnswerResult, Citation, SearchResult

    monkeypatch.setattr(
        "enrichfold.search.search",
        AsyncMock(return_value=[SearchResult(url="https://example.com")]),
    )
    monkeypatch.setattr(
        "enrichfold.search.ask",
        AsyncMock(
            return_value=AnswerResult(
                "Answer", (Citation("https://example.com"),), "perplexity", "sonar"
            )
        ),
    )
    server = mcp_server.build_server()
    assert (await _call(server, "search", {"query": "q"}))["results"][0][
        "url"
    ] == "https://example.com"
    answer = await _call(server, "ask", {"query": "q"})
    assert answer["answer"] == "Answer"
    assert answer["citations"][0]["url"] == "https://example.com"
