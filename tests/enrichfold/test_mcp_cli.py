"""MCP server, installer and CLI."""

from __future__ import annotations

import json

import pytest

from enrichfold import cli, install, mcp_server
from enrichfold.search import SearchResult


async def _call(server, name, args):
    out = await server.call_tool(name, args)
    if isinstance(out, tuple):  # mcp 1.x: (content, structured)
        return out[1]
    data = out.structured_content if hasattr(out, "structured_content") else out.structuredContent
    return data.get("result", data) if set(data) == {"result"} else data


def test_merge_mcp_json_is_idempotent_and_keeps_other_servers(tmp_path):
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}))
    assert install.merge_mcp_json(path) is True
    assert install.merge_mcp_json(path) is False
    servers = json.loads(path.read_text())["mcpServers"]
    assert servers["other"] == {"command": "x"}
    assert servers["enrichfold"] == {"command": "enrichfold-mcp", "args": []}


def test_plan_install_rejects_unknown_client():
    with pytest.raises(ValueError):
        install.plan_install("emacs")


def test_main_exits_with_install_hint_when_mcp_missing(monkeypatch, capsys):
    def _raise():
        raise ImportError("mcp")

    monkeypatch.setattr(mcp_server, "build_server", _raise)
    with pytest.raises(SystemExit) as exc:
        mcp_server.main()
    assert exc.value.code == 2
    assert 'pip install "enrichfold[mcp]"' in capsys.readouterr().err


async def test_search_tool_returns_fused_results(monkeypatch):
    pytest.importorskip("mcp")
    seen = {}

    async def fake_search(query, opts):
        seen["engines"] = opts.engines
        return [
            SearchResult(
                url="https://example.com",
                score=0.5,
                engines=("exa",),
                raw_by_engine={"exa": {"big": 1}},
            )
        ]

    monkeypatch.setattr("enrichfold.search.search", fake_search)
    server = mcp_server.build_server()
    out = await _call(server, "search", {"query": "q", "engines": "exa, tavily"})
    assert seen["engines"] == ("exa", "tavily")
    assert out["results"][0]["url"] == "https://example.com"
    assert "raw_by_engine" not in out["results"][0]


async def test_answer_tool_rejects_unknown_engine():
    pytest.importorskip("mcp")
    server = mcp_server.build_server()
    out = await _call(server, "answer", {"query": "q", "engine": "nope", "model": "m"})
    assert "unknown engine" in out["error"]


def test_list_engines_reports_key_status(monkeypatch, capsys):
    monkeypatch.setenv("EXA_API_KEY", "test")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    with pytest.raises(SystemExit):
        cli.main(["list-engines", "--json"])
    rows = {r["name"]: r for r in json.loads(capsys.readouterr().out)}
    assert rows["exa"]["available"] is True
    assert rows["tavily"]["available"] is False
    assert rows["duckduckgo"]["requires_key"] is False
