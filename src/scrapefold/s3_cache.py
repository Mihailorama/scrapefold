"""Process-local sidecar index and background writer for shared S3 page packs."""

from __future__ import annotations

import atexit
import gzip
import hashlib
import json
import logging
import math
import os
import threading
import time
from contextlib import closing, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from queue import Empty, Full, Queue
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from scrapefold.cache import _result_from_dict, _result_to_dict
from scrapefold.detection import is_suspicious
from scrapefold.result import ScrapeResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Config:
    bucket: str
    endpoint_url: str | None = None
    prefix: str = "pages/"
    index_refresh_s: float = 60
    index_dir: str | Path | None = None
    shutdown_timeout_s: float = 3
    pack_size_bytes: int = 16 * 1024 * 1024
    flush_interval_s: float = 60

    def __post_init__(self) -> None:
        if not self.bucket or not self.prefix.strip("/"):
            raise ValueError("S3 cache requires a bucket and a nonempty prefix")
        for value in (
            self.index_refresh_s,
            self.pack_size_bytes,
            self.flush_interval_s,
            self.shutdown_timeout_s,
        ):
            if not math.isfinite(value) or not 0 <= value <= threading.TIMEOUT_MAX:
                raise ValueError("Invalid S3 cache threshold")


def _key(url: str) -> str:
    parts = urlsplit(url)
    if parts.username is not None:
        raise ValueError("Credential-bearing URL")
    return parts._replace(netloc=parts.netloc.lower(), fragment="").geturl()


def _client(config: _Config) -> Any:
    import boto3
    from botocore.config import Config

    return boto3.Session().client(
        "s3",
        endpoint_url=config.endpoint_url,
        config=Config(
            connect_timeout=3,
            read_timeout=10,
            retries={"total_max_attempts": 1},
            s3={"addressing_style": "path" if config.endpoint_url else "auto"},
            request_checksum_calculation="when_required",
        ),
    )


def _retryable(exc: Exception) -> bool:
    response = getattr(exc, "response", {})
    code = response.get("Error", {}).get("Code", "")
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return (
        status in (429, 503, 507)
        or code.startswith("Throttl")
        or code
        in {
            "InsufficientCapacity",
            "SlowDown",
            "RequestLimitExceeded",
            "TooManyRequestsException",
        }
    )


class _Cache:
    def __init__(self, config: _Config):
        self.config = config
        self.client = _client(config)
        self.prefix = config.prefix.rstrip("/") + "/"
        self.index: dict[str, tuple[str, dict[str, Any]]] = {}
        self.seen: set[str] = set()
        self.index_dir = None
        if config.index_dir is not None:
            scope = json.dumps([config.endpoint_url, config.bucket, self.prefix]).encode()
            self.index_dir = Path(config.index_dir) / hashlib.sha256(scope).hexdigest()
        self.stopping = threading.Event()
        self.refresh_requested = threading.Event()
        self.exit_deadline = math.inf
        self.lock = threading.Lock()
        self.queue: Queue[tuple[str, ScrapeResult, float] | None] = Queue(maxsize=256)
        self.writer = threading.Thread(target=self._write, daemon=True, name="s3-page-cache")
        self.refresher = threading.Thread(target=self._refresh_loop, daemon=True, name="s3-index")
        self.writer.start()
        self.refresher.start()

    def _get(self, key: str, **kwargs: str) -> bytes:
        response = self.client.get_object(Bucket=self.config.bucket, Key=key, **kwargs)
        with closing(response["Body"]) as body:
            if "Range" in kwargs and response["ResponseMetadata"]["HTTPStatusCode"] != 206:
                raise ValueError("Store ignored byte range")
            return body.read()

    def _merge(self, name: str, data: bytes) -> None:
        pack = self.prefix + "packs/" + name.removesuffix(".json") + ".gz"
        for url, entry in json.loads(data).items():
            for alias in (url, _key(entry["final_url"])):
                with self.lock:
                    old = self.index.get(alias)
                    if old is None or entry["fetched_at"] > old[1]["fetched_at"]:
                        self.index[alias] = (pack, entry)
        self.seen.add(name)

    def _refresh_loop(self) -> None:
        if self.index_dir is not None:
            try:
                self.index_dir.mkdir(parents=True, exist_ok=True)
                for path in self.index_dir.glob("*.json"):
                    if self.stopping.is_set():
                        return
                    try:
                        self._merge(path.name, path.read_bytes())
                    except Exception as exc:
                        logger.warning("Ignoring local S3 index (%s)", type(exc).__name__)
            except OSError as exc:
                logger.warning("Disabling local S3 index (%s)", type(exc).__name__)
                self.index_dir = None
        while not self.stopping.is_set():
            self.refresh_requested.clear()
            try:
                self._refresh()
            except Exception as exc:
                logger.warning("S3 index refresh failed (%s)", type(exc).__name__)
            if not self.stopping.is_set():
                self.refresh_requested.wait(self.config.index_refresh_s or None)

    def _download(self, pending: Queue[str]) -> None:
        while not self.stopping.is_set():
            try:
                name = pending.get_nowait()
            except Empty:
                return
            try:
                data = self._get(self.prefix + "index/" + name)
                self._merge(name, data)
                if self.index_dir is not None:
                    tmp = self.index_dir / (uuid4().hex + ".tmp")
                    tmp.write_bytes(data)
                    tmp.replace(self.index_dir / name)
            except Exception as exc:
                logger.warning("S3 sidecar load failed (%s)", type(exc).__name__)

    def _refresh(self) -> None:
        prefix = self.prefix + "index/"
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.config.bucket, Prefix=prefix):
            if self.stopping.is_set():
                return
            pending: Queue[str] = Queue()
            for item in page.get("Contents", []):
                name = item["Key"].removeprefix(prefix)
                if name.endswith(".json") and Path(name).name == name and name not in self.seen:
                    pending.put(name)
            # ThreadPoolExecutor joins its workers at interpreter exit, even on a stuck GET.
            workers = [
                threading.Thread(target=self._download, args=(pending,), daemon=True)
                for _ in range(min(4, pending.qsize()))
            ]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()

    def read(self, url: str, max_age_s: float | None) -> ScrapeResult | None:
        if self.config.index_refresh_s == 0:
            self.refresh_requested.set()
        with self.lock:
            hit = self.index.get(_key(url))
        if not hit:
            return None
        pack, entry = hit
        if max_age_s is not None and time.time() - entry["fetched_at"] > max_age_s:
            return None
        start = entry["offset"]
        end = start + entry["length"] - 1
        data = self._get(pack, Range=f"bytes={start}-{end}")
        result = _result_from_dict(json.loads(gzip.decompress(data)))
        result.meta.update(
            cached=True, fetched_at=entry["fetched_at"], final_url=entry["final_url"]
        )
        return result

    def enqueue(self, url: str, result: ScrapeResult) -> None:
        try:
            self.queue.put_nowait((url, result, time.time()))
        except Full:
            logger.warning("S3 page cache queue full, dropping page")

    def _put(self, key: str, data: bytes) -> None:
        for attempt in range(10):
            if time.monotonic() >= self.exit_deadline:
                raise TimeoutError("S3 shutdown deadline reached")
            try:
                self.client.put_object(Bucket=self.config.bucket, Key=key, Body=data)
                return
            except Exception as exc:
                if attempt == 9 or not _retryable(exc):
                    raise
                if self.stopping.wait(min(2**attempt, 120)):
                    raise

    def _write(self) -> None:
        item = self.queue.get()
        while item is not None:
            pack = bytearray()
            entries: dict[str, Any] = {}
            deadline = time.monotonic() + self.config.flush_interval_s
            while item is not None:
                if time.monotonic() >= self.exit_deadline:
                    logger.warning(
                        "S3 page cache shutdown deadline reached, dropping pending pages"
                    )
                    return
                try:
                    _append(pack, entries, *item)
                except Exception as exc:
                    logger.warning("S3 page cache dropped page (%s)", type(exc).__name__)
                if self.stopping.is_set() and self.queue.empty():
                    item = None
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0 or len(pack) >= self.config.pack_size_bytes:
                    break
                try:
                    item = self.queue.get(timeout=remaining)
                except Empty:
                    break
            if pack:
                name = uuid4().hex
                try:
                    self._put(f"{self.prefix}packs/{name}.gz", bytes(pack))
                    self._put(f"{self.prefix}index/{name}.json", json.dumps(entries).encode())
                except Exception as exc:
                    logger.warning("S3 page cache dropped pack %s (%s)", name, type(exc).__name__)
            if item is not None:
                item = self.queue.get()


def _append(
    pack: bytearray, entries: dict[str, Any], url: str, result: ScrapeResult, fetched_at: float
) -> None:
    if result.meta.get("target_warning") or result.is_empty() or is_suspicious(result):
        return
    final = str(result.meta.get("final_url") or result.url)
    _key(final)  # Reject embedded credentials on redirects too.
    # Avoid sharing response cookies, headers and provider diagnostics.
    clean = replace(result, meta={"status_code": result.status_code}, failures=[], attempts=[])
    member = gzip.compress(
        json.dumps(_result_to_dict(clean), default=str).encode(), compresslevel=3
    )
    entries[_key(url)] = dict(
        offset=len(pack),
        length=len(member),
        final_url=final,
        engine=result.engine,
        status=result.status_code,
        fetched_at=fetched_at,
    )
    pack.extend(member)


_caches: dict[_Config, _Cache] = {}
_lock = threading.Lock()


def _after_fork() -> None:
    global _lock
    _lock = threading.Lock()
    _caches.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


@atexit.register
def _shutdown() -> None:
    start = time.monotonic()
    for cache in _caches.values():
        cache.exit_deadline = start + cache.config.shutdown_timeout_s
        cache.stopping.set()
        cache.refresh_requested.set()
        with suppress(Full):
            cache.queue.put_nowait(None)
    for cache in _caches.values():
        cache.writer.join(timeout=max(0, cache.exit_deadline - time.monotonic()))
        if cache.writer.is_alive():
            logger.warning("S3 page cache shutdown deadline reached, abandoning writer")
        elif not cache.refresher.is_alive():
            cache.client.close()
    _caches.clear()


def lookup(url: str, options: dict[str, Any]) -> tuple[_Cache | None, ScrapeResult | None]:
    cache = None
    try:
        settings = dict(options)
        max_age = settings.pop("max_age_s", None)
        if max_age is not None and (not math.isfinite(max_age) or max_age < 0):
            raise ValueError("Invalid S3 cache max_age_s")
        config = _Config(**settings)
        with _lock:
            cache = _caches.get(config)
            if cache is None:
                cache = _caches[config] = _Cache(config)
        return cache, cache.read(url, max_age)
    except Exception as exc:
        logger.warning("S3 page cache miss (%s), fetching normally", type(exc).__name__)
        return cache, None
