"""Offline checks for the HTTP-only network boundary."""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import secrets
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from scrapefold.gateway import network
from scrapefold.gateway.network import Fetcher

PUBLIC = "93.184.216.34"
URL = "http://page.test/"


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "localhost",
        "localhost.",
        "169.254.169.254",
        "169.254.1.1",
        "10.1.2.3",
        "172.16.0.2",
        "192.168.1.2",
        "100.64.0.0",
        "100.127.255.255",
        "0.0.0.0",
        "224.0.0.1",
        "240.1.2.3",
        "168.63.129.16",
        "192.0.2.1",
        "192.0.0.8",
        "192.88.99.1",
        "[::]",
        "[::1]",
        "[fc00::1]",
        "[fd00::1]",
        "[fe80::1]",
        "[ff02::1]",
        "[::ffff:127.0.0.1]",
        "[::ffff:a00:1]",
        "[2002:7f00:1::]",
        "[64:ff9b::a00:1]",
        "[64:ff9b:1::7f00:1]",
        "[::127.0.0.1]",
        "2130706433",
        "0177.0.0.1",
        "0x7f000001",
        "0x7f.0.0.1",
        "127.1",
        "127.1.",
        "user@127.0.0.1",
    ],
)
async def test_blocked_address(host, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("unexpected DNS or connection")

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "getaddrinfo", unexpected)
    monkeypatch.setattr(loop, "create_connection", unexpected)
    with pytest.raises(ValueError):
        await Fetcher().fetch(f"http://{host}/")


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/hosts",
        "ftp://page.test/",
        "data:,hi",
        "ws://page.test/",
        "https://user:pass@page.test/",
    ],
)
async def test_blocked_scheme_or_credentials(url):
    with pytest.raises(ValueError):
        await Fetcher().fetch(url)


@pytest.fixture
async def origin(monkeypatch):
    state = SimpleNamespace(
        answers=[PUBLIC],
        lookups=[],
        connections=[],
        requests=[],
        body=b"ok",
        headers=b"Content-Type: text/html",
        status=b"200 OK",
        stall=None,
    )

    async def serve(reader, writer):
        try:
            state.requests.append(await reader.readuntil(b"\r\n\r\n"))
            if state.stall:
                state.stall.set()
                await reader.read()
                return
            writer.write(
                b"HTTP/1.1 " + state.status + b"\r\n" + state.headers + b"\r\n\r\n" + state.body
            )
            await writer.drain()
        finally:
            writer.close()

    loop = asyncio.get_running_loop()
    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    connect = loop.create_connection

    async def resolve(host, port, **kwargs):
        state.lookups.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in state.answers]

    async def local(factory, host, port, **kwargs):
        state.connections.append(host)
        assert host == PUBLIC
        return await connect(factory, *server.sockets[0].getsockname())

    monkeypatch.setattr(loop, "getaddrinfo", resolve)
    monkeypatch.setattr(loop, "create_connection", local)
    async with server:
        yield state


@pytest.mark.parametrize("answers", [["10.0.0.1"], [PUBLIC, "::1"], []])
async def test_private_dns(origin, answers):
    origin.answers = answers
    with pytest.raises(ValueError, match="DNS"):
        await Fetcher().fetch(URL)
    assert not origin.connections


async def test_rebinding(origin, monkeypatch):
    loop = asyncio.get_running_loop()
    resolve = loop.getaddrinfo

    async def rebind(*args, **kwargs):
        result = await resolve(*args, **kwargs)
        origin.answers = ["127.0.0.1"]
        return result

    monkeypatch.setattr(loop, "getaddrinfo", rebind)
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:8080")
    assert (await Fetcher().fetch(URL)).content == b"ok"
    assert origin.lookups == ["page.test."]
    assert origin.connections == [PUBLIC]
    assert b"Host: page.test\r\n" in origin.requests[0]
    with pytest.raises(ValueError, match="DNS"):
        await Fetcher().fetch(URL)
    assert origin.connections == [PUBLIC]


async def test_private_redirect(origin):
    origin.status = b"302 Found"
    origin.headers = b"Location: http://169.254.169.254/"
    with pytest.raises(ValueError, match="non-public"):
        await Fetcher().fetch(URL)
    assert origin.connections == [PUBLIC]


@pytest.mark.parametrize("compressed", [True, False])
async def test_oversize_download(origin, monkeypatch, compressed):
    monkeypatch.setattr(network, "MAX_BYTES", 1024)
    origin.body = b"x" * 100000
    if compressed:
        origin.body = gzip.compress(origin.body)
        origin.headers = b"Content-Encoding: gzip"
    with pytest.raises(ValueError, match="limit"):
        await Fetcher().fetch(URL)


def call(**options):
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "scrape_url", "arguments": {"url": URL, "mode": "free", **options}},
    }


@asynccontextmanager
async def session_context(monkeypatch):
    from scrapefold.gateway.server import build_app

    key = secrets.token_urlsafe()
    monkeypatch.setenv("SCRAPEFOLD_API_KEY", key)
    monkeypatch.setenv("SCRAPEFOLD_HTTP_HOSTS", "localhost:*")
    app = build_app()
    headers = {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {key}"}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost:8000",
            headers=headers,
        ) as session,
    ):
        yield session


def test_start_without_key(monkeypatch):
    from scrapefold.gateway.server import main

    monkeypatch.delenv("SCRAPEFOLD_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="SCRAPEFOLD_API_KEY"):
        main()


async def test_missing_and_wrong_key(monkeypatch):
    async with session_context(monkeypatch) as client:
        del client.headers["authorization"]
        health = await client.get("/health")
        assert health.status_code == 200 and not health.content
        assert (await client.post("/mcp", json=call())).status_code == 401
        client.headers["authorization"] = "Bearer " + secrets.token_urlsafe()
        assert (await client.post("/mcp", json=call())).status_code == 401


async def test_only_scrape(monkeypatch):
    async with session_context(monkeypatch) as client:
        reply = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert [t["name"] for t in reply.json()["result"]["tools"]] == ["scrape_url"]


@pytest.mark.parametrize(
    "options", [{"engines": "firecrawl"}, {"engines": "telegram,jina"}, {"mode": "quality"}]
)
async def test_paid_engine(monkeypatch, options):
    async with session_context(monkeypatch) as client:
        monkeypatch.setenv("FIRECRAWL_API_KEY", secrets.token_urlsafe())

        async def forbidden(*args):
            pytest.fail("worker should not run")

        monkeypatch.setattr("scrapefold.gateway.server.run_worker", forbidden)
        reply = (await client.post("/mcp", json=call(**options))).json()
        assert "error" in reply or reply["result"]["isError"]


async def test_untrusted_options(monkeypatch, origin):
    async with session_context(monkeypatch) as client:
        options = dict(proxy="http://127.0.0.1", headers={"X-Test": "bad"}, cookies={"name": "bad"})
        reply = (
            await client.post(
                "/mcp", json=call(extra={**options, "engines": ["firecrawl"]}, **options)
            )
        ).json()
        if origin.requests:
            assert origin.connections == [PUBLIC]
            assert b"bad" not in origin.requests[0] and b"Authorization:" not in origin.requests[0]
            assert reply["result"]["structuredContent"]["engine"] == "requests"
        else:
            assert "error" in reply or reply["result"]["isError"]


async def test_slow_and_overload(monkeypatch, origin):
    async with session_context(monkeypatch) as client:
        from scrapefold.gateway import server

        origin.stall = asyncio.Event()

        async def download(url, *args):
            await Fetcher().fetch(url)
            pytest.fail("unexpected response")

        monkeypatch.setattr(server, "run_worker", download)
        monkeypatch.setattr(server, "WORKER_SECONDS", 2)
        pending = asyncio.create_task(client.post("/mcp", json=call()))
        await asyncio.wait_for(origin.stall.wait(), 2)
        assert (await client.post("/mcp", json=call())).status_code == 429
        result = (await asyncio.wait_for(pending, 5)).json()["result"]["structuredContent"]
        assert "timed out" in result["error"]


async def test_oversize_response(monkeypatch, origin):
    async with session_context(monkeypatch) as client:
        origin.body = b"x" * 600000
        origin.headers = b"Content-Type: text/plain"
        response = await client.post("/mcp", json=call())
        assert len(response.content) < 5_000_000
        assert response.json()["result"]["structuredContent"]["error"] == "result too large"


async def test_telegram(monkeypatch):
    async with session_context(monkeypatch) as client:

        async def preview(self, url, data):
            assert url == "https://t.me/s/demo" and data is None
            return httpx.Response(
                200,
                request=httpx.Request("GET", url),
                headers={"content-type": "text/html"},
                text='<div class="tgme_widget_message" data-post="demo/1"><div class="tgme_widget_message_text">hello</div></div>',
            )

        monkeypatch.setattr(Fetcher, "fetch", preview)
        response = await client.post("/mcp", json=call(url="https://t.me/demo", engines="telegram"))
        assert response.status_code == 200
        assert response.json()["result"]["structuredContent"]["social"]["text"] == "hello"


async def test_private_subresource_and_websocket(monkeypatch, origin):
    async with session_context(monkeypatch) as client:
        pytest.importorskip("playwright")
        if not os.getenv("PLAYWRIGHT_BROWSERS_PATH"):
            pytest.skip("install Chromium and set PLAYWRIGHT_BROWSERS_PATH")
        hits = []

        async def trap(reader, writer):
            hits.append(True)
            writer.close()

        async with await asyncio.start_server(trap, "127.0.0.1", 0) as listener:
            host = f"127.0.0.1:{listener.sockets[0].getsockname()[1]}"
            origin.body = f"""<body><script>
              document.body.append("rendered");
              fetch("http://{host}/").catch(()=>document.body.append(" denied"));
              new WebSocket("ws://{host}/");
            </script><script src="http://{host}/private.js"></script></body>""".encode()
            response = await client.post("/mcp", json=call())
        assert not hits and origin.connections == [PUBLIC]
        page = response.json()["result"]["structuredContent"]
        assert "error" not in page, page.get("error")
        assert page["engine"] == "playwright" and "rendered" in page["text"]


@pytest.mark.parametrize("path", ["@demo", "watch?v=abcdefghijk"])
def test_youtube_metadata_and_captions(path, monkeypatch):
    from scrapefold.gateway import worker

    channel = "UC" + "x" * 22
    video = {
        "playabilityStatus": {"status": "OK"},
        "videoDetails": {
            "videoId": "abcdefghijk",
            "title": "Sample Title",
            "lengthSeconds": "90",
            "channelId": channel,
            "shortDescription": "Example",
            "author": "Sample",
            "viewCount": "120",
        },
        "captions": {
            "playerCaptionsTracklistRenderer": {
                "captionTracks": [
                    {
                        "baseUrl": "https://www.youtube.com/api/timedtext?v=abcdefghijk&lang=en",
                        "name": {"simpleText": "English"},
                        "languageCode": "en",
                        "vssId": ".en",
                    }
                ]
            }
        },
    }
    tab = {"title": "Videos", "selected": True, "content": {"richGridRenderer": {"contents": []}}}
    profile = {
        "metadata": {
            "channelMetadataRenderer": {
                "title": "Sample Title",
                "externalId": channel,
                "description": "Example",
            }
        },
        "contents": {"twoColumnBrowseResultsRenderer": {"tabs": [{"tabRenderer": tab}]}},
    }

    def download(url, data=None):
        req = httpx.Request("GET", url)
        route = req.url.path
        if route == "/watch":
            body = "ytInitialPlayerResponse = " + json.dumps(video)
        elif route.startswith("/@demo"):
            body = "ytInitialData = " + json.dumps(profile)
        elif route == "/youtubei/v1/next":
            return httpx.Response(
                200, request=req, json={"contents": {"twoColumnWatchNextResults": {}}}
            )
        elif route == "/youtubei/v1/player":
            return httpx.Response(200, request=req, json=video)
        elif route == "/api/timedtext":
            return httpx.Response(
                200, request=req, json={"events": [{"segs": [{"utf8": "caption"}]}]}
            )
        else:
            raise ValueError("unavailable resource")
        return httpx.Response(200, request=req, text=f"<html><script>var {body};</script></html>")

    monkeypatch.setattr(worker, "fetch", download)
    result = worker.scrape("https://www.youtube.com/" + path, None, True)
    assert result.engine == "yt-dlp" and result.json["channel_id"] == channel
    assert "Sample Title" in result.text
    if path.startswith("watch"):
        assert result.json["transcript"] == "caption" and result.json["duration"] == 90


def test_worker_denies_tcp_and_udp():
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import socket
from scrapefold.gateway.worker import isolate
isolate()
for family in (socket.AF_INET, socket.AF_INET6):
    for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
        try:
            socket.socket(family,kind)
        except PermissionError:
            continue
        raise AssertionError("worker network available")
""",
        ],
        check=True,
        timeout=20,
    )


async def test_serialized_limit(monkeypatch):
    monkeypatch.setattr("scrapefold.gateway.server.MAX_RESPONSE", 100)
    async with session_context(monkeypatch) as client:
        response = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )
        assert response.status_code == 502 and len(response.content) < 100
