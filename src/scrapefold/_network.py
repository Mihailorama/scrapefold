"""Bounded HTTP downloads pinned to public addresses at every hop."""

from __future__ import annotations

import asyncio
import re
import socket
import zlib
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network

import httpx

MAX_HOPS = 5
_SPECIAL_V4 = (ip_network("192.0.0.0/24"), ip_network("192.88.99.0/24"))
_UNICAST = ip_network("2000::/3")
_SPECIAL = tuple(ip_network(n) for n in ("2001::/23", "2002::/16", "3fff::/20"))


def _public(ip: IPv4Address | IPv6Address) -> bool:
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return False
    if isinstance(ip, IPv6Address):
        # Exclude translation, tunnel and scoped addresses, including NAT64 and 6to4.
        return not ip.scope_id and ip in _UNICAST and not any(ip in n for n in _SPECIAL)
    # Also exclude legacy relay space and the Azure platform virtual address.
    return str(ip) != "168.63.129.16" and not any(ip in n for n in _SPECIAL_V4)


def target(value: str) -> httpx.URL:
    if len(value) > 8192 or "\\" in value or any(ord(c) < 33 for c in value):
        raise ValueError("invalid URL")
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL as exc:
        raise ValueError("invalid URL") from exc
    host = url.raw_host.decode("ascii").rstrip(".")
    if url.scheme not in ("http", "https") or not host or url.userinfo or "%" in host:
        raise ValueError("invalid HTTP destination")
    try:
        addr = ip_address(host)
    except ValueError:
        if (
            not re.fullmatch(r"[a-z0-9.-]+", host)
            or "." not in host
            or host.endswith(".localhost")
            or re.fullmatch(r"(?:0x[\da-f]+|\d+)(?:\.(?:0x[\da-f]+|\d+))*", host)
        ):
            raise ValueError("invalid hostname") from None
    else:
        if not _public(addr):
            raise ValueError("non-public address")
    return url


async def _pin(url: httpx.URL) -> httpx.URL:
    host = url.raw_host.decode("ascii").rstrip(".")
    try:
        return url.copy_with(host=str(ip_address(host)))  # literal checked by target()
    except ValueError:
        pass
    records = await asyncio.get_running_loop().getaddrinfo(
        host + ".", url.port or (443 if url.scheme == "https" else 80), type=socket.SOCK_STREAM
    )
    addresses = [ip_address(row[4][0]) for row in records]
    if not addresses or not all(map(_public, addresses)):
        raise ValueError("non-public DNS answer")
    # Prefer IPv4 on hosts without working IPv6 routing.
    return url.copy_with(host=str(min(addresses, key=lambda a: a.version)))


class FileTooLargeError(ValueError):
    """The transfer or its decompressed content exceeded the byte budget."""


class PublicFetcher:
    """One budget for all requests, including redirects."""

    response_headers: tuple[str, ...] = ("content-type", "content-disposition")

    def __init__(self, *, max_bytes: int, timeout_s: float, max_requests: int = MAX_HOPS + 1):
        self.max_bytes = self.remaining = self.wire = max_bytes
        self.requests = max_requests
        self.timeout_s = timeout_s

    async def fetch(self, value: str, data: bytes | None = None) -> httpx.Response:
        url = target(value)
        for _ in range(MAX_HOPS + 1):
            self.requests -= 1
            if self.requests < 0 or self.remaining <= 0 or self.wire <= 0:
                raise ValueError("request limit exceeded")
            pinned = await _pin(url)
            headers = {"Host": url.netloc.decode("ascii"), "Accept-Encoding": "gzip, identity"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            # Never reuse a TLS session or cookies across origins sharing a pinned IP.
            async with (
                httpx.AsyncClient(trust_env=False, timeout=self.timeout_s) as client,
                client.stream(
                    "GET" if data is None else "POST",
                    pinned,
                    headers=headers,
                    content=data,
                    extensions={"sni_hostname": url.raw_host.decode("ascii")},
                ) as response,
            ):
                if response.has_redirect_location and data is None:
                    url = target(str(url.join(response.headers["location"])))
                    continue
                if not response.is_success:
                    # Name the requested site, not the pinned address.
                    raise httpx.HTTPStatusError(
                        f"HTTP {response.status_code} for {url}",
                        request=httpx.Request(response.request.method, url),
                        response=response,
                    )
                body = await self._read(response)
                return httpx.Response(
                    response.status_code,
                    request=httpx.Request("GET", url),
                    headers={
                        name: response.headers.get(name, "").encode()
                        for name in self.response_headers
                    },
                    content=body,
                )
        raise ValueError("redirect limit exceeded")

    async def _read(self, response: httpx.Response) -> bytes:
        encoding = response.headers.get("content-encoding", "identity").lower()
        if encoding not in ("gzip", "identity"):
            raise ValueError("unsupported encoding")
        decoder = zlib.decompressobj(31) if encoding == "gzip" else None
        body = bytearray()
        async for chunk in response.aiter_raw():
            self.wire -= len(chunk)
            if self.wire < 0:
                raise FileTooLargeError(f"wire limit exceeded ({self.max_bytes} bytes)")
            # Bound allocations inside zlib, before any decoded chunk reaches Python.
            if decoder:
                chunk = decoder.decompress(chunk, self.remaining + 1)
            self.remaining -= len(chunk)
            if self.remaining < 0:
                raise FileTooLargeError(f"download limit exceeded ({self.max_bytes} bytes)")
            body.extend(chunk)
        if decoder and (not decoder.eof or decoder.unused_data):
            raise ValueError("invalid gzip stream")
        return bytes(body)
