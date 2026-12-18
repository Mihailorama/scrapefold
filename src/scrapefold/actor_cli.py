"""``scrapefold actor``: Apify Store search, input schema, runs and dataset items (SCRAPEFOLD-65).

Plain REST over httpx, so it works without the ``apify`` extra. Token from
``APIFY_TOKEN`` or ``APIFY_API_TOKEN`` (env or ~/.config/scrapefold/env).
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx
import typer

API = "https://api.apify.com/v2"

app = typer.Typer(
    help="Apify actors: search the Store, read an input schema, run, fetch dataset items.",
    no_args_is_help=True,
)


def _token() -> str:
    token = os.getenv("APIFY_TOKEN") or os.getenv("APIFY_API_TOKEN")
    if not token:
        typer.echo("APIFY_TOKEN is not set (env or ~/.config/scrapefold/env)", err=True)
        raise typer.Exit(code=1)
    return token


def _call(method: str, path: str, missing_ok: bool = False, **kwargs: Any) -> Any:
    headers = {"Authorization": f"Bearer {_token()}"}
    try:
        r = httpx.request(method, f"{API}{path}", headers=headers, timeout=90, **kwargs)
    except httpx.HTTPError as exc:
        typer.echo(f"apify request failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    if missing_ok and r.status_code == 404:
        return None
    if r.status_code >= 400:
        typer.echo(f"apify {r.status_code}: {r.text[:300]}", err=True)
        raise typer.Exit(code=1)
    return r.json()


def _actor_path(actor_id: str) -> str:
    return actor_id.replace("/", "~")


def _emit(data: Any, json_out: bool, lines: list[str]) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False) if json_out else "\n".join(lines))


def _run_summary(run: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": run.get("id"),
        "status": run.get("status"),
        "dataset_id": run.get("defaultDatasetId"),
        "actor_id": run.get("actId"),
        "usage_usd": run.get("usageTotalUsd"),
    }


@app.command()
def search(
    query: str = typer.Argument(..., help="Words to look for in the Apify Store."),
    limit: int = typer.Option(10, "--limit"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Search the Apify Store for actors."""
    items = _call("GET", "/store", params={"search": query, "limit": limit})["data"]["items"]
    out = [
        {
            "id": f"{i.get('username')}/{i.get('name')}",
            "title": i.get("title"),
            "description": i.get("description"),
            "pricing": (i.get("currentPricingInfo") or {}).get("pricingModel"),
            "users_30d": (i.get("stats") or {}).get("totalUsers30Days"),
        }
        for i in items
    ]
    _emit(out, json_out, [f"{o['id']}  {o['title']}  [{o['pricing']}]" for o in out])


@app.command()
def info(
    actor_id: str = typer.Argument(..., help="e.g. apify/instagram-scraper"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Show an actor's description and the input schema of its default build."""
    actor = _call("GET", f"/acts/{_actor_path(actor_id)}")["data"]
    build = _call("GET", f"/acts/{_actor_path(actor_id)}/builds/default")["data"]
    schema = (build.get("actorDefinition") or {}).get("input")
    if schema is None and build.get("inputSchema"):
        schema = json.loads(build["inputSchema"])
    out = {
        "id": f"{actor.get('username')}/{actor.get('name')}",
        "title": actor.get("title"),
        "description": actor.get("description"),
        "input_schema": schema,
    }
    _emit(out, json_out, [f"{out['id']}: {out['title']}", json.dumps(schema, indent=2)])


@app.command()
def run(
    actor_id: str = typer.Argument(..., help="e.g. apify/instagram-scraper"),
    input_json: str = typer.Option("{}", "--input", help="Actor input as a JSON object."),
    wait: int = typer.Option(
        60, "--wait", help="Seconds to wait for the run to finish (0 = return at once)."
    ),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Start an actor run; returns run id, status and dataset id."""
    try:
        payload = json.loads(input_json)
    except json.JSONDecodeError as exc:
        typer.echo(f"--input is not valid JSON: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    deadline = time.monotonic() + wait
    data = _call(
        "POST",
        f"/acts/{_actor_path(actor_id)}/runs",
        params={"waitForFinish": min(wait, 60)},
        json=payload,
    )["data"]
    # The API waits at most 60 s per call; keep polling the run until --wait runs out.
    while data.get("status") in ("READY", "RUNNING") and (left := deadline - time.monotonic()) > 1:
        data = _call(
            "GET", f"/actor-runs/{data['id']}", params={"waitForFinish": min(int(left), 60)}
        )["data"]
    out = _run_summary(data)
    _emit(out, json_out, [f"{k}: {v}" for k, v in out.items()])


@app.command()
def status(
    run_id: str = typer.Argument(...),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Show a run's status and dataset id."""
    out = _run_summary(_call("GET", f"/actor-runs/{run_id}")["data"])
    _emit(out, json_out, [f"{k}: {v}" for k, v in out.items()])


@app.command()
def items(
    dataset_or_run_id: str = typer.Argument(
        ..., help="Dataset id, or a run id (its default dataset)."
    ),
    limit: int = typer.Option(100, "--limit"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Fetch dataset items as JSON (one object per line without --json)."""
    params = {"limit": limit, "clean": "true", "format": "json"}
    data = _call("GET", f"/datasets/{dataset_or_run_id}/items", missing_ok=True, params=params)
    if data is None:
        data = _call("GET", f"/actor-runs/{dataset_or_run_id}/dataset/items", params=params)
    _emit(data, json_out, [json.dumps(i, ensure_ascii=False) for i in data])
