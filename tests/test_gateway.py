"""Offline checks for the HTTP-only network boundary."""

from __future__ import annotations

import asyncio
import gzip
import socket
from types import SimpleNamespace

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
    )

    async def serve(reader, writer):
        try:
            state.requests.append(await reader.readuntil(b"\r\n\r\n"))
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
