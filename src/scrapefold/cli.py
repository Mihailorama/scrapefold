"""scrapefold — Typer CLI entry point.

Subcommands: batch, classifieds, search, ask, places, email, fetch, scrape, actor, monitor, crawl, list-engines, classify, install, doctor, update, mcp.
--json flag everywhere; errors fatal with non-zero exit code.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import httpx
import typer

import scrapefold
from scrapefold import AllEnginesFailed, ScrapeOptions, classify_url
from scrapefold.engines import list_engine_names
from scrapefold.result import ScrapeResult

app = typer.Typer(
    help="Scrape pages, search the web, get cited answers and find places.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(scrapefold.__version__)
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Print version and exit.",
    ),
) -> None:
    from scrapefold.envfile import ensure_env_loaded

    ensure_env_loaded()


@app.command()
def search(
    query: str,
    engines: str | None = typer.Option(
        None, "--engines", "--engine", help="Comma-separated engine names."
    ),
    subreddit: str | None = typer.Option(
        None, "--subreddit", "--reddit", help="Limit Reddit to a,b or r/a,r/b."
    ),
    count: int = 10,
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Search the web and merge ranked hits."""
    from enrichfold.cli import _search

    raise typer.Exit(
        _search(
            argparse.Namespace(
                query=query, engines=engines, count=count, json=json_out, subreddit=subreddit
            )
        )
    )


@app.command()
def ask(
    query: str,
    engine: str = "perplexity",
    model: str | None = None,
    timeout: float = 240.0,
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Answer with citations via perplexity, gemini, openai, openrouter or grok."""
    from enrichfold.cli import _ask

    raise typer.Exit(
        _ask(
            argparse.Namespace(
                query=query, engine=engine, model=model, timeout=timeout, json=json_out
            )
        )
    )


@app.command()
def places(
    query: str,
    latitude: float = typer.Option(..., "--latitude", "--lat", min=-90, max=90),
    longitude: float = typer.Option(..., "--longitude", "--lng", min=-180, max=180),
    radius_m: int = typer.Option(..., min=1),
    provider: str = typer.Option(..., help="google (free), scrapingdog or serpapi"),
    max_requests: int = typer.Option(1, min=1),
    language: str | None = None,
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Find Google Maps places within a radius, with a request cap."""
    try:
        result = asyncio.run(
            scrapefold.find_places(
                query,
                latitude,
                longitude,
                radius_m,
                provider=provider,
                max_requests=max_requests,
                language=language,
            )
        )
    except (scrapefold.SearchEngineError, ValueError, httpx.HTTPError) as exc:
        typer.echo(json.dumps({"error": str(exc)}) if json_out else str(exc), err=not json_out)
        raise typer.Exit(1) from exc
    if json_out:
        typer.echo(json.dumps(asdict(result), ensure_ascii=False))
    else:
        for place in result.places:
            typer.echo(f"{place.name}  {place.address}  {place.source_url}")
        if result.truncated:
            typer.echo("Results may be incomplete.", err=True)


email = typer.Typer(help="Find or verify a work email.", no_args_is_help=True)
app.add_typer(email, name="email")


@email.command("find")
def email_find(
    first: str = typer.Option(...),
    last: str = typer.Option(...),
    domain: str = typer.Option(...),
    allow_paid: bool = False,
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Find a published work address for a person."""
    from enrichfold.cli import _email

    raise typer.Exit(
        _email(
            argparse.Namespace(
                action="find",
                first=first,
                last=last,
                domain=domain,
                allow_paid=allow_paid,
                json=json_out,
            )
        )
    )


@email.command("verify")
def email_verify(
    address: str,
    allow_paid: bool = False,
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Check deliverability of an email address."""
    from enrichfold.cli import _email

    raise typer.Exit(
        _email(
            argparse.Namespace(
                action="verify", address=address, allow_paid=allow_paid, json=json_out
            )
        )
    )


def _engines_arg(engines: str | None) -> tuple[str, ...] | None:
    if engines is None:
        return None
    return tuple(e.strip() for e in engines.split(",") if e.strip())


# ---------------------------------------------------------------------------
# scrape
# ---------------------------------------------------------------------------


@app.command()
def classifieds(
    url: str,
    pages: int = typer.Option(1, min=1, help="Maximum number of listing pages."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Extract listing cards from Avito, Cian, Auto.ru or Youla."""
    from scrapefold.classifieds import classifieds as collect

    try:
        items = asyncio.run(collect(url, pages))
    except (AllEnginesFailed, ValueError) as exc:
        typer.echo(json.dumps({"error": str(exc)}) if json_out else str(exc), err=not json_out)
        raise typer.Exit(1) from exc
    if json_out:
        typer.echo(json.dumps({"items": items}, ensure_ascii=False))
    else:
        for item in items:
            typer.echo(f"{item['title']}  {item['price'] or '—'}  {item['url']}")


@app.command()
def scrape(
    url: str = typer.Argument(..., help="URL to scrape."),
    mode: str = typer.Option(
        "balanced", "--mode", help="balanced, quality, fast, free or copy_first"
    ),
    engines: str | None = typer.Option(
        None,
        "--engines",
        "--provider",
        help="Comma-separated engines to try in order (e.g. 'jina,firecrawl'). "
        "Default: the automatic fallback ladder for the URL.",
    ),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON to stdout."),
    output: Path | None = typer.Option(  # noqa: B008
        None, "--output", help="Write markdown to PATH instead of stdout."
    ),
    focus: str | None = typer.Option(
        None,
        "--focus",
        help="Keep only markdown blocks relevant to this query (BM25), saving tokens.",
    ),
) -> None:
    """Scrape a single URL and print the markdown (or full JSON with --json)."""
    try:
        opts = ScrapeOptions(engines=_engines_arg(engines), mode=mode)  # type: ignore[arg-type]
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    try:
        result: ScrapeResult = asyncio.run(scrapefold.scrape(url, opts))
    except AllEnginesFailed as exc:
        typer.echo(f"all engines failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    if focus:
        from scrapefold.focus import focus_markdown

        result = replace(result, markdown=focus_markdown(result.markdown, focus))

    if json_out:
        typer.echo(json.dumps(asdict(result), default=str))
        return

    if output is not None:
        output.write_text(result.markdown)
        return

    typer.echo(result.markdown)


@app.command()
def batch(
    file: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),  # noqa: B008
    concurrency: int = typer.Option(100, "--concurrency", min=1),
    mode: str = typer.Option("balanced", "--mode"),
) -> None:
    """Read one URL per line and print one JSON outcome per completed page."""
    try:
        opts = ScrapeOptions(mode=mode)  # type: ignore[arg-type]
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    async def run() -> bool:
        failed = False
        with file.open(encoding="utf-8") as lines:
            urls = (line.strip() for line in lines if line.strip())
            async for result in scrapefold.scrape_many(urls, opts, concurrency):
                if isinstance(result, AllEnginesFailed):
                    failed = True
                    row: dict[str, object] = {
                        "url": result.url,
                        "requested_url": result.requested_url,
                        "error": result.message,
                        "reason": result.reason,
                        "failures": result.failures,
                    }
                else:
                    row = asdict(result) | {"requested_url": result.meta.get("requested_url")}
                typer.echo(json.dumps(row, default=str))
        return failed

    if asyncio.run(run()):
        raise typer.Exit(1)


_FETCH_EPILOG = (
    "Examples for agents:\n\n"
    "  scrapefold fetch https://example.com\n\n"
    "  scrapefold fetch https://example.com --provider jina,firecrawl --json\n\n"
    "Markdown goes to stdout, errors to stderr with exit code 1. Keys come from the "
    "environment or ~/.config/scrapefold/env (chmod 600). --json adds engine, status "
    "and the html/text slots."
)
app.command(
    "fetch",
    help="Fetch one page as clean markdown, falling back across providers until one works.",
    epilog=_FETCH_EPILOG,
)(scrape)


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------


@app.command()
def crawl(
    url: str = typer.Argument(..., help="Root URL to crawl."),
    max_pages: int = typer.Option(100, "--max-pages", help="Maximum pages to fetch (default 100)."),
    output: Path | None = typer.Option(  # noqa: B008
        None,
        "--output",
        help="Output .md file path for the stitched crawl result.",
    ),
    per_page_dir: Path | None = typer.Option(  # noqa: B008
        None,
        "--per-page-dir",
        help="Write each crawled page as <sha256(url)[:16]>.md into DIR.",
    ),
    concurrency: int = typer.Option(4, "--concurrency", min=1, help="Pages fetched at once."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON summary to stdout."),
) -> None:
    """Crawl a site → produce one stitched markdown file and/or per-page files."""
    opts = ScrapeOptions(max_pages=max_pages)

    try:
        crawl_result: Any = asyncio.run(
            scrapefold.crawl_site(url, opts=opts, output=output, concurrency=concurrency)
        )
    except Exception as exc:
        typer.echo(f"crawl failed for {url}: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    # Write per-page files if requested
    if per_page_dir is not None:
        per_page_dir.mkdir(parents=True, exist_ok=True)
        for page in crawl_result.pages:
            slug = hashlib.sha256(page.url.encode()).hexdigest()[:16]
            page_path = per_page_dir / f"{slug}.md"
            page_path.write_text(page.markdown)
            typer.echo(f"wrote {page_path} ({page.url})", err=True)

    stitched_path: Path | None = getattr(crawl_result, "stitched_path", None)

    if json_out:
        typer.echo(json.dumps({"output": str(stitched_path) if stitched_path else None}))
        return

    if stitched_path is not None:
        typer.echo(str(stitched_path))


# ---------------------------------------------------------------------------
# list-engines
# ---------------------------------------------------------------------------


@app.command("list-engines")
def list_engines_cmd(
    json_out: bool = typer.Option(False, "--json", help="Emit JSON list to stdout."),
) -> None:
    """Print every engine registered in the lazy registry."""
    names = list_engine_names()
    if json_out:
        typer.echo(json.dumps(names))
        return
    for name in names:
        typer.echo(name)


# ---------------------------------------------------------------------------
# classify
# ---------------------------------------------------------------------------


@app.command()
def classify(
    url: str = typer.Argument(..., help="URL to classify."),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON to stdout."),
) -> None:
    """Print the SiteClass scrapefold's router would assign to a URL."""
    site_class = classify_url(url)
    if json_out:
        typer.echo(json.dumps({"url": url, "site_class": site_class}))
        return
    typer.echo(site_class)


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------


def _doctor_report() -> dict[str, Any]:
    """Collect the health-check data for ``scrapefold doctor``."""
    import importlib.util
    import platform

    from scrapefold.engines import get_engine
    from scrapefold.envfile import extra_engines
    from scrapefold.ladders import OPT_IN_BROWSERS, flatten_ladder, get_ladder, with_extra_browsers

    names = flatten_ladder(with_extra_browsers(get_ladder("static_general"), extra_engines()))
    optional = [name for name in OPT_IN_BROWSERS if name not in names]
    general: dict[str, dict[str, str]] = {}
    engines: dict[str, str] = {}
    for name in list_engine_names():
        try:
            cls = get_engine(name)
            engines[name] = "ok"
            if name in names or name in optional:
                engine = cls()
                if not engine.is_installed():
                    status = "not installed"
                else:
                    if name == "camoufox":
                        from scrapefold.engines.camoufox import _browser_executable

                        _browser_executable()
                    status = "ready" if engine.is_available() else "no key"
        except Exception as exc:
            engines[name] = f"unavailable: {exc}"
            status = "not installed"
        if name in names or name in optional:
            general[name] = {"status": status, "install": _install_hint(name)}

    return {
        "version": scrapefold.__version__,
        "python": platform.python_version(),
        "mcp_extra": importlib.util.find_spec("mcp") is not None,
        "engines": engines,
        "general": {name: general[name] for name in names},
        "optional": {name: general[name] for name in optional},
    }


def _install_hint(name: str) -> str:
    extra = {"scrapling_stealth": "scrapling"}.get(name, name)
    package = (
        f'"scrapefold[{extra}]"'
        if extra
        in {
            "impersonate",
            "obscura",
            "shardbrowser",
            "clearcote",
            "fortress",
            "scrapling",
            "cloakbrowser",
            "camoufox",
            "pydoll",
            "selenium",
            "crawl4ai",
            "firecrawl",
            "scrapingbee",
        }
        else "scrapefold"
    )
    setup = {
        "obscura": "install -Dm755 ./obscura ~/.local/bin/obscura",
        "scrapling": "patchright install chromium",
        "camoufox": "python -m camoufox fetch",
        "shardbrowser": "shardx install",
        "cloakbrowser": "cloakbrowser login",
        "crawl4ai": "crawl4ai-setup",
    }
    if name in {"lightpanda", "moli"}:
        return f"install -Dm755 ./{name} ~/.local/bin/{name}"
    command = f"pip install {package}"
    return f"{command} && {setup[extra]}" if extra in setup else command


@app.command()
def doctor(
    json_out: bool = typer.Option(False, "--json", help="Emit JSON report to stdout."),
) -> None:
    """Health check: version, MCP extra, and per-engine availability."""
    report = _doctor_report()

    if json_out:
        typer.echo(json.dumps(report))
        return

    typer.echo(f"scrapefold {report['version']} · python {report['python']}")
    if report["mcp_extra"]:
        typer.echo("mcp extra: installed (scrapefold-mcp ready)")
    else:
        typer.echo('mcp extra: NOT installed — pip install "scrapefold[mcp]" for the MCP server')

    ok = [name for name, status in report["engines"].items() if status == "ok"]
    missing = {n: s for n, s in report["engines"].items() if s != "ok"}
    typer.echo(f"engines: {len(ok)}/{len(report['engines'])} importable")
    for name, status in missing.items():
        typer.echo(f"  {name}: {status}")
    for key, title in (("general", "General ladder"), ("optional", "Optional browsers")):
        if report[key]:
            typer.echo(title)
            for name, info in report[key].items():
                typer.echo(f"  {name}: {info['status']} — {info['install']}")


# ---------------------------------------------------------------------------
# update
# ---------------------------------------------------------------------------


@app.command()
def update(
    check: bool = typer.Option(
        False, "--check", help="Only check PyPI for a newer version; don't install."
    ),
    extras: str | None = typer.Option(
        None,
        "--extras",
        help='Comma-separated extras to include in the upgrade (e.g. "mcp,firecrawl").',
    ),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON to stdout (with --check)."),
) -> None:
    """Self-update: check PyPI and upgrade scrapefold via pip."""
    import subprocess

    from scrapefold import update as update_mod

    current = scrapefold.__version__

    if check:
        try:
            latest = update_mod.latest_version()
        except Exception as exc:
            typer.echo(f"update check failed: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        newer = update_mod.is_newer(latest, current)
        if json_out:
            typer.echo(
                json.dumps({"current": current, "latest": latest, "update_available": newer})
            )
            return
        if newer:
            typer.echo(f"update available: {current} → {latest} (run: scrapefold update)")
        else:
            typer.echo(f"up to date: {current}")
        return

    argv = update_mod.build_update_argv(extras)
    typer.echo(f"running: {' '.join(argv)}", err=True)
    try:
        subprocess.run(argv, check=True)
    except Exception as exc:
        typer.echo(f"update failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo("updated — run 'scrapefold doctor' to verify")


# ---------------------------------------------------------------------------
# install
# ---------------------------------------------------------------------------


@app.command()
def install(
    client: str = typer.Argument(
        "generic",
        help="Where to register the MCP server: claude | codex | cursor | vscode | generic.",
    ),
    print_only: bool = typer.Option(
        False, "--print-only", help="Show what would be done without executing."
    ),
    json_out: bool = typer.Option(
        False, "--json", help="Emit the generic mcpServers config JSON and exit."
    ),
) -> None:
    """One-click registration of the scrapefold MCP server into an AI client."""
    from scrapefold import install as install_mod

    if json_out:
        typer.echo(json.dumps(install_mod.mcp_config(), indent=2))
        return

    try:
        plan = install_mod.plan_install(client)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    try:
        typer.echo(install_mod.apply_plan(plan, print_only=print_only))
    except Exception as exc:
        typer.echo(f"install failed for {client}: {exc}", err=True)
        raise typer.Exit(code=1) from exc


from scrapefold.actor_cli import app as _actor_app  # noqa: E402
from scrapefold.monitor_cli import app as _monitor_app  # noqa: E402

app.add_typer(_actor_app, name="actor")
app.add_typer(_monitor_app, name="monitor")


@app.command()
def mcp() -> None:
    """Run the scrapefold MCP server over stdio (same as scrapefold-mcp)."""
    from scrapefold.mcp_server import main as serve

    serve()


def main() -> None:
    """Console-script entry point — referenced by pyproject `[project.scripts]`."""
    app()


if __name__ == "__main__":
    main()
