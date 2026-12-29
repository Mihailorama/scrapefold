"""Authenticated, bounded Streamable HTTP for a single free tool."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
import tempfile
import zlib
from contextlib import suppress
from typing import Any, Literal

import httpx
import psutil
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from scrapefold.gateway.network import Fetcher, target

MAX_RESPONSE = 5_000_000
WORKER_SECONDS = 23
WORKER_RSS = 950 * 1024**2


async def _exchange(proc: asyncio.subprocess.Process) -> dict[str, Any]:
    assert proc.stdin and proc.stdout
    client = Fetcher()
    while line := await proc.stdout.readline():
        message = json.loads(line)
        if "result" in message:
            return message["result"]
        data = message["data"]
        try:
            res = await client.fetch(message["fetch"], data.encode() if data is not None else None)
        except (ValueError, httpx.HTTPError, httpx.InvalidURL, OSError, zlib.error):
            proc.stdin.write(b'{"error":"fetch denied or failed"}\n')
        else:
            meta = {
                "url": str(res.url),
                "type": res.headers["content-type"],
                "status": res.status_code,
                "size": len(res.content),
            }
            proc.stdin.write(json.dumps(meta).encode() + b"\n")
            proc.stdin.write(res.content)
        await proc.stdin.drain()
    return {"error": "fetch denied or failed"}


def _tree(root: psutil.Process) -> list[psutil.Process]:
    with suppress(psutil.NoSuchProcess):
        return [root, *root.children(recursive=True)]
    return []


def _over_budget(root: psutil.Process) -> bool:
    total = 0
    for process in _tree(root):
        with suppress(psutil.NoSuchProcess):
            total += process.memory_info().rss
    return total > WORKER_RSS


async def run_worker(url: str, engines: str | None, render_js: bool) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as home:
        env = {"HOME": home, "TMPDIR": home, "PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"}
        if "PLAYWRIGHT_BROWSERS_PATH" in os.environ:
            env["PLAYWRIGHT_BROWSERS_PATH"] = os.environ["PLAYWRIGHT_BROWSERS_PATH"]
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "scrapefold.gateway.worker",
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=1_100_000,
        )
        root = psutil.Process(proc.pid)
        assert proc.stdin
        proc.stdin.write(
            json.dumps(dict(url=url, engines=engines, render_js=render_js)).encode() + b"\n"
        )
        exchange = asyncio.create_task(_exchange(proc))
        try:
            while not exchange.done():
                await asyncio.wait([exchange], timeout=0.15)
                if not exchange.done() and await asyncio.to_thread(_over_budget, root):
                    return {"error": "worker memory limit exceeded"}
            return exchange.result()
        finally:
            exchange.cancel()
            for process in reversed(_tree(root)):
                with suppress(psutil.NoSuchProcess):
                    process.kill()
            await asyncio.gather(exchange, proc.wait(), return_exceptions=True)


async def scrape_url(
    url: str,
    engines: Literal["telegram"] | None = None,
    render_js: bool = True,
    mode: Literal["free"] = "free",
) -> dict[str, Any]:
    """Fetch a public HTTP(S) URL as Markdown with free engines only."""
    try:
        target(url)
        async with asyncio.timeout(WORKER_SECONDS):
            return await run_worker(url, engines, render_js)
    except TimeoutError:
        return {"error": "scrape timed out"}
    except (ValueError, OSError, psutil.Error):
        return {"error": "invalid destination or worker failure"}


def build_app() -> Starlette:
    key = os.getenv("SCRAPEFOLD_API_KEY", "")
    if not key.isascii() or not key.isprintable() or not key.strip() or " " in key:
        raise ValueError("SCRAPEFOLD_API_KEY must be a nonempty ASCII bearer key")
    expected = b"Bearer " + key.encode()
    server = MCPServer("scrapefold", log_level="WARNING")
    server.tool()(scrape_url)
    hosts = os.getenv("SCRAPEFOLD_HTTP_HOSTS", "localhost:*,127.0.0.1:*,[::1]:*").split(",")
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        max_request_body_size=16384,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts),
    )
    app.add_middleware(_guard, expected=expected)
    return app


def _guard(app: ASGIApp, expected: bytes) -> ASGIApp:
    busy = asyncio.Lock()

    async def gateway(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        # The SDK can serialize a result twice (text and structured content).
        rejected = False

        async def bounded(message: Message) -> None:
            nonlocal rejected
            if message["type"] == "http.response.start":
                length = Headers(raw=message["headers"]).get("content-length")
                if length is None or int(length) >= MAX_RESPONSE:
                    rejected = True
                    await JSONResponse({"error": "response too large"}, status_code=502)(
                        scope, receive, send
                    )
            if not rejected:
                await send(message)

        response: Response
        if scope["path"] == "/health" and scope["method"] == "GET":
            response = Response(status_code=200)
        elif not secrets.compare_digest(
            Headers(scope=scope).get("authorization", "").encode("latin1"), expected
        ):
            response = Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
        elif scope["path"] != "/mcp" or scope["method"] != "POST":
            response = Response(status_code=404)
        elif busy.locked():
            response = JSONResponse(
                {"error": "server busy"}, status_code=429, headers={"Retry-After": "1"}
            )
        else:
            async with busy:
                try:
                    async with asyncio.timeout(27):
                        await app(scope, receive, bounded)
                    return
                except TimeoutError:
                    response = JSONResponse({"error": "request timed out"}, status_code=504)
        await response(scope, receive, send)

    return gateway


def main() -> None:
    try:
        app = build_app()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    uvicorn.run(
        app,
        host=os.getenv("SCRAPEFOLD_HTTP_HOST", "127.0.0.1"),
        port=8000,
        ws="none",
        access_log=False,
        proxy_headers=False,
        limit_concurrency=32,
    )
