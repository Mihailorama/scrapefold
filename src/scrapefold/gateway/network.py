"""The only network client available to HTTP tools."""

from __future__ import annotations

import httpx

from scrapefold._network import PublicFetcher
from scrapefold._network import target as target

MAX_BYTES = 8_000_000
MAX_REQUESTS = 48


class Fetcher(PublicFetcher):
    """One budget per call, shared by redirects, page resources and captions."""

    response_headers = ("content-type",)

    def __init__(self) -> None:
        super().__init__(max_bytes=MAX_BYTES, timeout_s=8, max_requests=MAX_REQUESTS)

    async def fetch(self, value: str, data: bytes | None = None) -> httpx.Response:
        if data is not None:
            url = target(value)
            if url.raw_host not in (b"www.youtube.com", b"youtubei.googleapis.com") or not (
                url.scheme == "https" and url.path.startswith("/youtubei/v1/")
            ):
                raise ValueError("invalid API destination")
        return await super().fetch(value, data)
