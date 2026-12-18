"""Enrichfold MCP server (stdio).

Exposes multi-engine web search and answer engines to MCP clients (Claude Code,
Codex, Cursor, VS Code, ...). Requires the ``mcp`` extra::

    pip install "enrichfold[mcp]"

Register it with ``enrichfold install claude`` (or codex, cursor, vscode,
generic). Provider keys are read from the server's environment or from
``~/.config/enrichfold/env`` (chmod 600), for example ``EXA_API_KEY`` or
``TAVILY_API_KEY``; DuckDuckGo works without a key.

Tools:
    - search        query -> RRF-fused results with per-engine scores
    - list_engines  every search engine and whether its key is set
    - answer        web-grounded answer with citations from one answer engine
"""

from __future__ import annotations

import sys
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from mcp.server.mcpserver import MCPServer

_INSTALL_HINT = 'enrichfold-mcp requires the "mcp" extra:\n\n    pip install "enrichfold[mcp]"\n'

_INSTRUCTIONS = (
    "Enrichfold searches the web across many engines at once and keeps the source "
    "behind every result. Use search to find sources about a company, person or "
    "topic, list_engines to see which engines have keys, and answer for a cited "
    "answer from Perplexity, Gemini, OpenAI, OpenRouter or Grok."
)


def _split(value: str | None) -> tuple[str, ...] | None:
    names = tuple(v.strip() for v in (value or "").split(",") if v.strip())
    return names or None


def _answer_engines() -> dict[str, Any]:
    from enrichfold.search import (
        GeminiAnswerEngine,
        GrokAnswerEngine,
        OpenAIAnswerEngine,
        OpenRouterAnswerEngine,
        PerplexityAnswerEngine,
    )

    return {
        e.NAME: e
        for e in (
            PerplexityAnswerEngine,
            GeminiAnswerEngine,
            OpenAIAnswerEngine,
            OpenRouterAnswerEngine,
            GrokAnswerEngine,
        )
    }


def engine_status() -> list[dict[str, Any]]:
    """Every registered search engine with key availability."""
    from enrichfold.search import get_search_engine, list_search_engine_names

    status = []
    for name in list_search_engine_names():
        engine = get_search_engine(name)()
        status.append(
            {
                "name": name,
                "requires_key": engine.REQUIRES_API_KEY,
                "available": engine.is_available(),
            }
        )
    return status


def _server_class() -> type[MCPServer]:
    try:  # mcp 2.x
        from mcp.server.mcpserver import MCPServer
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP as MCPServer
    return MCPServer


def build_server() -> MCPServer:
    """Construct the MCP server. Raises ImportError if ``mcp`` is missing."""
    server_class = _server_class()

    from enrichfold.search import SearchEngineError, SearchOptions
    from enrichfold.search import search as _search

    server = server_class("enrichfold", instructions=_INSTRUCTIONS)

    @server.tool()
    async def search(
        query: str,
        engines: str | None = None,
        count: int = 10,
        country: str | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Search the web across several engines and fuse the results.

        Args:
            query: What to search for, e.g. "example.com company".
            engines: Optional comma-separated engine names (see list_engines).
                Default: every engine with a key, else DuckDuckGo.
            count: Maximum number of fused results.
            country: Two-letter country code, e.g. "us".
            language: Two-letter language code, e.g. "en".
        """
        opts = SearchOptions(
            count=count, engines=_split(engines), country=country, language=language
        )
        try:
            results = await _search(query, opts)
        except SearchEngineError as exc:
            return {"query": query, "error": str(exc), "results": []}
        return {
            "query": query,
            "results": [
                {k: v for k, v in asdict(r).items() if k != "raw_by_engine"}
                for r in results
            ],
        }

    @server.tool()
    def list_engines() -> list[dict[str, Any]]:
        """List search engines and whether each one has its API key set."""
        return engine_status()

    @server.tool()
    async def answer(
        query: str, engine: str = "perplexity", model: str | None = None
    ) -> dict[str, Any]:
        """Get a web-grounded answer with citations from one answer engine.

        Args:
            query: The question.
            engine: One of perplexity (default), gemini, openai, openrouter, grok.
            model: The vendor model id. Defaults: perplexity "sonar", gemini
                "gemini-4-neon" (slow, 1-2 minutes). Required for openai,
                openrouter and grok (e.g. "grok-4.7").
        """
        from enrichfold.cli import ASK_MODELS

        engines = _answer_engines()
        if engine not in engines:
            return {"error": f"unknown engine {engine!r}; expected one of {sorted(engines)}"}
        model = model or ASK_MODELS.get(engine)
        if not model:
            return {"error": f"{engine}: model is required"}
        try:
            result = await engines[engine](model).answer(query)
        except (SearchEngineError, ValueError) as exc:
            return {"error": str(exc)}
        return {
            "answer": result.text,
            "text": result.text,  # kept for clients of 0.11
            "citations": [asdict(c) for c in result.citations],
            "engine": result.engine,
            "model": result.model,
        }

    return server


def main() -> None:
    """Console-script entry point for ``enrichfold-mcp`` (stdio transport)."""
    from enrichfold.config import load_env_file

    env = load_env_file()
    if env.state == "refused":
        print(f"enrichfold: not reading {env.path}: {env.reason}", file=sys.stderr)
    try:
        server = build_server()
    except ImportError:
        print(_INSTALL_HINT, file=sys.stderr)
        sys.exit(2)
    server.run()


if __name__ == "__main__":
    main()
