"""DataForSEO Google organic SERP (ENRICHFOLD-36).

``dataforseo`` uses the live endpoint (``/v3/serp/google/organic/live/regular``,
$4 per 1K, seconds). ``dataforseo_standard`` posts to the standard queue
(``task_post``, $1.20 per 1K) and polls ``task_get`` until the task is
done, which can take minutes. Both prices cover the first 10 results with
DataForSEO's default poisoned-result resolution enabled (2026-12-29).

Auth is HTTP Basic with ``DATAFORSEO_LOGIN`` (or ``DATAFORSEO_USERNAME``) and
``DATAFORSEO_PASSWORD``. ``location_code`` defaults to 2840 (United States) and
``language_code`` to ``opts.language`` or ``en``; override with the
``dataforseo_location_code`` / ``dataforseo_location_name`` extras. Items of
type ``organic`` become hits (``url``, ``title``, ``description``).
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx

from enrichfold.search.dates import parse_date
from enrichfold.search.engines.base import (
    SearchEngine,
    SearchEngineError,
    check_response,
)
from enrichfold.search.options import SearchOptions, strip_extra_prefix
from enrichfold.search.types import SearchHit

_BASE = "https://api.dataforseo.com/v3/serp/google/organic"


def build_task(query: str, opts: SearchOptions) -> dict[str, Any]:
    task: dict[str, Any] = {
        "keyword": query,
        "language_code": opts.language or "en",
        "depth": max(10, opts.count),
    }
    extra = strip_extra_prefix(opts.extra, "dataforseo_")
    if "location_name" not in extra:
        task["location_code"] = 2840
    task.update(extra)
    return task


def _hits(data: dict[str, Any], count: int) -> list[SearchHit]:
    task = (data.get("tasks") or [{}])[0]
    if task.get("status_code") != 20000:
        raise SearchEngineError(
            "dataforseo", f"{task.get('status_code')}: {task.get('status_message')}"
        )
    items = ((task.get("result") or [{}])[0] or {}).get("items") or []
    return [
        SearchHit(
            url=i["url"],
            title=i.get("title") or "",
            snippet=i.get("description") or "",
            published_at=parse_date(i.get("timestamp") or i.get("date")),
            raw=i,
        )
        for i in items
        if i.get("type") == "organic" and i.get("url")
    ][:count]


class DataForSEOSearchEngine(SearchEngine):
    NAME = "dataforseo"
    REQUIRES_API_KEY = True
    ESTIMATED_COST_USD = 0.004

    def __init__(self, login: str | None = None, password: str | None = None) -> None:
        self.login = login or os.getenv("DATAFORSEO_LOGIN") or os.getenv("DATAFORSEO_USERNAME")
        super().__init__(password or os.getenv("DATAFORSEO_PASSWORD"))

    def is_available(self) -> bool:
        return bool(self.login and self.api_key)

    def _client(self, opts: SearchOptions) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=float(max(opts.timeout_s, 60)),
            auth=(self.login or "", self.api_key or ""),
        )

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        async with self._client(opts) as client:
            response = await client.post(f"{_BASE}/live/regular", json=[build_task(query, opts)])
        check_response(response)
        return _hits(response.json(), opts.count)


class DataForSEOStandardSearchEngine(DataForSEOSearchEngine):
    NAME = "dataforseo_standard"
    ESTIMATED_COST_USD = 0.0012
    WAIT_S = 900.0
    POLL_S = 15.0

    async def _search(self, query: str, opts: SearchOptions) -> list[SearchHit]:
        async with self._client(opts) as client:
            response = await client.post(f"{_BASE}/task_post", json=[build_task(query, opts)])
            check_response(response)
            task = (response.json().get("tasks") or [{}])[0]
            if task.get("status_code") != 20100:  # "Task Created."
                raise SearchEngineError(
                    self.NAME,
                    f"{task.get('status_code')}: {task.get('status_message')}",
                )
            deadline = time.monotonic() + self.WAIT_S
            while time.monotonic() < deadline:
                await asyncio.sleep(self.POLL_S)
                response = await client.get(f"{_BASE}/task_get/regular/{task['id']}")
                check_response(response)
                data = response.json()
                status = ((data.get("tasks") or [{}])[0]).get("status_code")
                if status not in (40601, 40602):  # task handed / in queue
                    return _hits(data, opts.count)
        raise SearchEngineError(self.NAME, f"task {task['id']} not ready after {self.WAIT_S:.0f}s")


__all__ = ["DataForSEOSearchEngine", "DataForSEOStandardSearchEngine", "build_task"]
