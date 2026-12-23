"""Firecrawl v2 page monitors (SCRAPEFOLD-80)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated, Any, NoReturn

import httpx
import typer

app = typer.Typer(help="Manage scheduled Firecrawl page monitors.", no_args_is_help=True)


def _fail(reason: str, json_out: bool) -> NoReturn:
    typer.echo(reason, err=True)
    if json_out:
        typer.echo(json.dumps({"error": reason}))
    raise typer.Exit(1)


def _call(
    json_out: bool,
    method: str,
    *parts: str,
    body: dict[str, Any] | None = None,
    limit: str | None = None,
    status: str | None = None,
) -> None:
    from scrapefold.engines.firecrawl import FirecrawlEngine

    engine = FirecrawlEngine()
    try:
        result = asyncio.run(engine.monitor(method, *parts, body=body, limit=limit, status=status))
    except httpx.HTTPError as exc:
        _fail(f"Firecrawl request failed ({type(exc).__name__})", json_out)
    except ValueError as exc:
        _fail(str(exc), json_out)
    typer.echo(
        json.dumps(
            {**result, "engine": engine.NAME}, ensure_ascii=False, indent=None if json_out else 2
        )
    )


@app.command()
def create(
    file: str | None = typer.Option(
        None, "--file", help="JSON file or - for stdin. Without flags, read stdin."
    ),
    name: str | None = None,
    schedule: str | None = typer.Option(None, help="Schedule text, e.g. daily."),
    goal: str | None = None,
    url: Annotated[
        list[str] | None, typer.Option("--url", help="Repeat for each scrape target.")
    ] = None,
    retention_days: str | None = None,
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Create a scheduled monitor from a JSON body or flags."""
    body: dict[str, Any]
    flags = any(v is not None for v in (name, schedule, goal, retention_days)) or bool(url)
    if flags:
        if file is not None or not name or not schedule or not url:
            _fail("Use --file alone or supply --name, --schedule and --url", json_out)
        body = {
            "name": name,
            "schedule": {"text": schedule},
            "targets": [{"type": "scrape", "urls": [u]} for u in url],
        }
        if goal is not None:
            body["goal"] = goal
        if retention_days is not None:
            if (
                not retention_days.isdecimal()
                or len(retention_days) > 3
                or not 1 <= int(retention_days) <= 365
            ):
                _fail("--retention-days must be 1 to 365", json_out)
            body["retentionDays"] = int(retention_days)
    else:
        if file is None and sys.stdin.isatty():
            _fail("Provide monitor JSON on stdin, use --file or supply creation flags", json_out)
        try:
            raw = (
                sys.stdin.read() if file in (None, "-") else Path(file).read_text(encoding="utf-8")
            )
            body = json.loads(raw)
        except (OSError, ValueError) as exc:
            _fail(f"Cannot read monitor JSON: {exc}", json_out)
        if not isinstance(body, dict):
            _fail("Monitor JSON must be an object", json_out)
    _call(json_out, "POST", body=body)


@app.command("list")
def list_monitors(limit: str | None = None, json_out: bool = typer.Option(False, "--json")) -> None:
    """List monitors."""
    _call(json_out, "GET", limit=limit)


@app.command()
def checks(
    monitor_id: str = typer.Argument(""),
    limit: str | None = None,
    status: str | None = None,
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """List checks for a monitor, optionally filtered by check status."""
    _call(json_out, "GET", monitor_id, "checks", limit=limit, status=status)


@app.command()
def check(
    monitor_id: str = typer.Argument(""),
    check_id: str = typer.Argument(""),
    limit: str | None = None,
    status: str | None = None,
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Read one check with page diffs, optionally filtered by page status."""
    _call(json_out, "GET", monitor_id, "checks", check_id, limit=limit, status=status)


@app.command()
def delete(
    monitor_id: str = typer.Argument(""), json_out: bool = typer.Option(False, "--json")
) -> None:
    """Delete the specified monitor."""
    _call(json_out, "DELETE", monitor_id)
