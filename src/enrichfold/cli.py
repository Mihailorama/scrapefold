"""``enrichfold`` command line: search, ask, engine status, MCP registration."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from importlib.metadata import version

from enrichfold.config import load_env_file

# CLI defaults only; the library still requires an explicit model.
ASK_MODELS = {
    "perplexity": "sonar",
    "gemini": "gemini-4-neon",
}
ASK_ENGINES = ("perplexity", "gemini", "openai", "openrouter", "grok")

EPILOG = """examples for agents:
  enrichfold search "acme corp pricing" --json
  enrichfold search "acme corp" --engines exa,tavily --count 5 --json
  enrichfold search "acme corp" --engines google --json          # cheapest ready Google provider
  enrichfold ask "who founded Acme Corp?" --json                 # perplexity sonar
  enrichfold ask "latest Acme news" --engine gemini --json       # Neon + Google Search, slow (~1-2 min)
  enrichfold ask "q" --engine gemini --model gemini-3.8-flash    # faster Gemini
  enrichfold doctor                                              # which engines have keys

search --json: {"query", "results": [{"engine", "engines", "title", "url", "snippet", "score"}]}
ask --json:    {"engine", "model", "answer", "citations": [{"url", "title", "snippet"}]}
errors (--json): {"error": "..."} on stdout, exit code 1

keys: environment variables, or KEY=VALUE lines in ~/.config/enrichfold/env
(chmod 600; another path via ENRICHFOLD_ENV_FILE). Environment wins."""


def _version() -> str:
    return version("scrapefold")


def _search(args: argparse.Namespace) -> int:
    from enrichfold.mcp_server import _split
    from enrichfold.search import SearchEngineError, SearchOptions, search

    opts = SearchOptions(count=args.count, engines=_split(args.engines))
    try:
        results = asyncio.run(search(args.query, opts))
    except SearchEngineError as exc:
        return _fail(args, str(exc))
    if args.json:
        rows = [
            {
                "engine": r.engines[0] if r.engines else "",
                "engines": list(r.engines),
                "title": r.title,
                "url": r.url,
                "snippet": r.snippet,
                "score": round(r.score, 6),
            }
            for r in results
        ]
        print(
            json.dumps(
                {"query": args.query, "results": rows}, ensure_ascii=False, indent=2
            )
        )
    else:
        for r in results:
            print(f"{r.score:.4f}  {r.url}  [{', '.join(r.engines)}]")
    return 0


def _fail(args: argparse.Namespace, message: str) -> int:
    if getattr(args, "json", False):
        print(json.dumps({"error": message}, ensure_ascii=False))
    else:
        print(f"enrichfold: {message}", file=sys.stderr)
    return 1


def _ask(args: argparse.Namespace) -> int:
    from enrichfold.mcp_server import _answer_engines
    from enrichfold.search import SearchEngineError

    engine_cls = _answer_engines()[args.engine]
    model = args.model or ASK_MODELS.get(args.engine, "")
    if not model:
        return _fail(args, f"{args.engine}: pass --model")
    engine = engine_cls(model, timeout_s=args.timeout)
    if not engine.is_available():
        return _fail(
            args, f"{args.engine}: no API key ({', '.join(engine_cls.KEY_ENV)})"
        )
    try:
        result = asyncio.run(engine.answer(args.query))
    except (SearchEngineError, ValueError) as exc:
        return _fail(args, str(exc))
    citations = [asdict(c) for c in result.citations]
    if args.json:
        out = {
            "engine": result.engine,
            "model": result.model,
            "answer": result.text,
            "citations": citations,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(result.text)
        if citations:
            print("\nSources:")
            for i, c in enumerate(citations, 1):
                print(f"[{i}] {c['title'] or c['url']} {c['url']}")
    return 0


def _google_order() -> list[dict[str, object]]:
    from enrichfold.search import get_search_engine
    from enrichfold.search.engines.google_search import GOOGLE_ORDER

    return [
        {"name": n, "ready": get_search_engine(n)().is_available()}
        for n in GOOGLE_ORDER
    ]


def _list_engines(args: argparse.Namespace) -> int:
    from enrichfold.mcp_server import engine_status

    rows = engine_status()
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            mark = "ready" if row["available"] else "no key"
            print(f"{row['name']:20} {mark}")
        order = " > ".join(g["name"] for g in _google_order())
        print(f"\ngoogle = cheapest ready of: {order}")
    return 0


def _doctor(args: argparse.Namespace) -> int:
    from enrichfold.mcp_server import engine_status

    try:
        import mcp  # noqa: F401

        has_mcp = True
    except ImportError:
        has_mcp = False
    from enrichfold.mcp_server import _answer_engines

    rows = engine_status()
    env = args.env_status
    report = {
        "version": _version(),
        "env_file": {"path": env.path, "state": env.state, "keys": list(env.keys)},
        "mcp_extra": has_mcp,
        "google_order": _google_order(),
        "answer_engines_ready": [
            name for name, cls in _answer_engines().items() if cls("x").is_available()
        ],
        "engines_ready": [r["name"] for r in rows if r["available"]],
        "engines_without_key": [r["name"] for r in rows if not r["available"]],
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"enrichfold {report['version']}")
        line = f"Env file: {env.path} ({env.state}"
        line += f", {len(env.keys)} keys)" if env.state == "loaded" else ")"
        print(line + (f": {env.reason}" if env.reason else ""))
        missing = 'missing, run: pip install "enrichfold[mcp]"'
        print(f"MCP extra: {'installed' if has_mcp else missing}")
        print(f"Engines ready: {', '.join(report['engines_ready']) or 'none'}")
        print(
            f"Engines without key: {', '.join(report['engines_without_key']) or 'none'}"
        )
        print(
            f"Answer engines ready: {', '.join(report['answer_engines_ready']) or 'none'}"
        )
        order = " > ".join(
            g["name"] + ("" if g["ready"] else " (no key)")
            for g in report["google_order"]
        )
        print(
            f"Google order (cheapest first, engine 'google' uses the first ready): {order}"
        )
    return 0


def _install(args: argparse.Namespace) -> int:
    from enrichfold.install import apply_plan, plan_install

    print(apply_plan(plan_install(args.client), print_only=args.print_only))
    return 0


def _mcp(args: argparse.Namespace) -> int:
    from enrichfold.mcp_server import main as serve

    serve()
    return 0


def build_parser() -> argparse.ArgumentParser:
    from enrichfold.install import CLIENTS

    parser = argparse.ArgumentParser(
        prog="enrichfold",
        description="Web search across many engines, and cited answers, for people and agents.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"enrichfold {_version()}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search", help="search the web across engines")
    p.add_argument("query")
    p.add_argument("--engines", help="comma-separated engine names")
    p.add_argument("--count", type=int, default=10)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_search)

    p = sub.add_parser("ask", help="a web-grounded answer with citations")
    p.add_argument("query")
    p.add_argument("--engine", choices=ASK_ENGINES, default="perplexity")
    p.add_argument(
        "--model",
        help="vendor model id; defaults: perplexity=sonar, gemini=gemini-4-neon",
    )
    p.add_argument(
        "--timeout",
        type=float,
        default=240.0,
        help="seconds (Gemini Neon can take 90+)",
    )
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_ask)

    p = sub.add_parser("list-engines", help="search engines and key status")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_list_engines)

    p = sub.add_parser("doctor", help="version, MCP extra and engine status")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_doctor)

    p = sub.add_parser("mcp", help="run the MCP server over stdio")
    p.set_defaults(func=_mcp)

    p = sub.add_parser("install", help="register the MCP server in a client")
    p.add_argument("client", choices=CLIENTS)
    p.add_argument(
        "--print", dest="print_only", action="store_true", help="show, do not change"
    )
    p.set_defaults(func=_install)
    return parser


def main(argv: list[str] | None = None) -> None:
    env = load_env_file()
    if env.state == "refused":
        print(f"enrichfold: not reading {env.path}: {env.reason}", file=sys.stderr)
    args = build_parser().parse_args(argv)
    args.env_status = env
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
