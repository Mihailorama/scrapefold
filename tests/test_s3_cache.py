"""Offline S3 wire tests, including a real interpreter-exit flush."""

import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest

import scrapefold
from scrapefold import ScrapeOptions, ScrapeResult, s3_cache, scrape

URL = "https://example.org/page?q=1"


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    objects = {}
    ranges = []
    prefixes = []
    published = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def reply(self, body, status=200):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_PUT(self):
            key = self.path.split("/", 2)[2]
            objects[key] = self.rfile.read(int(self.headers["Content-Length"]))
            self.reply(b"")
            if key.endswith(".json"):
                published.set()

        def do_GET(self):
            query = parse_qs(urlsplit(self.path).query)
            if "list-type" in query:
                prefix = query["prefix"][0]
                prefixes.append(prefix)
                items = "".join(
                    f"<Contents><Key>{k}</Key></Contents>"
                    for k in list(objects)
                    if k.startswith(prefix)
                )
                self.reply(f"<ListBucketResult>{items}</ListBucketResult>".encode())
                return
            key = self.path.split("/", 2)[2]
            if key not in objects:
                self.reply(b"<Error><Code>NoSuchKey</Code></Error>", 404)
            elif key.endswith(".json"):
                self.reply(objects[key])
            else:
                value = self.headers["Range"]
                ranges.append(value)
                start, end = map(int, value.removeprefix("bytes=").split("-"))
                self.reply(objects[key][start : end + 1], 206)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        config = dict(
            endpoint_url=f"http://127.0.0.1:{server.server_port}",
            bucket="example-bucket",
            prefix="shared",
        )
        try:
            yield config, objects, prefixes, ranges, published
        finally:
            s3_cache._shutdown()
            server.shutdown()
            thread.join()


def test_process_exit_and_fresh_reader(store):
    config, objects, prefixes, ranges, _ = store
    setup = """
import asyncio, json, sys, time
from unittest.mock import patch
from scrapefold import ScrapeOptions, ScrapeResult, scrape
assert 'boto3' not in sys.modules
settings = json.loads(sys.argv[1])
"""

    def run(script, *args):
        subprocess.run(
            [sys.executable, "-c", setup + script, json.dumps(config), *args],
            check=True,
            timeout=20,
        )

    run("""
with patch("scrapefold._walk") as walk:
    for path in ("first", "page"):
        url = f"https://EXAMPLE.org/{path}?q=1#fragment"
        walk.return_value = ScrapeResult(url,path,path,None,"requests",12,
            meta={"status_code":201,"final_url":"https://example.org/to/"+path,"cookies":{"foo":"bar"}})
        asyncio.run(scrape(url, ScrapeOptions(extra={"s3_cache":settings})))
""")
    assert len(objects) == 2
    index = json.loads(next(v for k, v in objects.items() if k.endswith(".json")))
    entry = index[URL]
    assert entry["offset"] > 0
    run(
        """
from scrapefold import s3_cache
cache, _ = s3_cache.lookup("https://example.org/warmup", settings)
deadline = time.monotonic() + 5
while "https://example.org/to/page" not in cache.index:
    assert time.monotonic() < deadline
    time.sleep(.01)
opts = ScrapeOptions(engines=("jina",), output_format="html", extra={"s3_cache":settings})
with patch("httpx.AsyncClient.send",side_effect=AssertionError) as send, patch("scrapefold._walk",side_effect=AssertionError) as walk:
    for url in ("HTTPS://example.org/page?q=1#other","https://example.org/to/page"):
        result = asyncio.run(scrape(url,opts))
        assert result.text == "page" and result.engine == "requests"
        assert result.status_code == 201 and result.elapsed_ms == 12
        assert result.meta["cached"] and "cookies" not in result.meta
        assert result.meta["fetched_at"] == float(sys.argv[2])
    send.assert_not_called()
    walk.assert_not_called()
""",
        str(entry["fetched_at"]),
    )
    assert prefixes and set(prefixes) == {"shared/index/"}
    assert ranges == [f"bytes={entry['offset']}-{entry['offset'] + entry['length'] - 1}"] * 2


def page(text="accepted", **meta):
    return ScrapeResult(URL, text, text, None, "requests", 1, meta=meta)


def options(config, **overrides):
    return ScrapeOptions(extra={"s3_cache": {**config, **overrides}})


@pytest.mark.parametrize("threshold", [{"pack_size_bytes": 1}, {"flush_interval_s": 0.02}])
async def test_refresh_age_and_read_failure(store, monkeypatch, threshold, caplog):
    config, objects, _, ranges, published = store
    config.update(index_refresh_s=0.05, **threshold)
    walk = AsyncMock(side_effect=[page("older"), page("newer"), page("fallback")])
    monkeypatch.setattr(scrapefold, "_walk", walk)
    cache, _ = s3_cache.lookup(URL, config)
    for expected in ("older", "newer"):
        published.clear()
        assert (await scrape(URL, options(config, max_age_s=0))).text == expected
        assert published.wait(3)
        wait_until(lambda: len(cache.seen) == walk.await_count)
    assert not ranges
    assert (await scrape(URL, options(config, max_age_s=None))).text == "newer"
    for key in list(objects):
        if key.endswith(".gz"):
            del objects[key]
    assert (await scrape(URL, options(config))).text == "fallback"
    assert "cache miss" in caplog.text
    assert walk.await_count == 3


async def test_rejected_pages_and_exceptions_not_published(store, monkeypatch):
    config, objects, *_ = store
    walk = AsyncMock(
        side_effect=[
            page(status_code=500),
            page("Just a moment..."),
            page("To scrape Google use our Google Search API"),
            page(target_warning="CAPTCHA"),
            RuntimeError,
        ]
    )
    monkeypatch.setattr(scrapefold, "_walk", walk)
    for _ in range(4):
        await scrape(URL, options(config))
    with pytest.raises(RuntimeError):
        await scrape(URL, options(config))
    s3_cache._shutdown()
    assert not objects


async def test_capacity_retries_do_not_block_scrape(store, monkeypatch, caplog):
    from botocore.exceptions import ClientError

    config, objects, *_ = store
    delays = []
    calls = []
    release = threading.Event()

    def fail(*args, **kwargs):
        calls.append(threading.current_thread())
        release.wait(3)
        code, status = [("InsufficientCapacity", 400), ("Other", 507), ("Throttling", 400)][
            len(calls) % 3
        ]
        raise ClientError(
            {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}, "PutObject"
        )

    monkeypatch.setattr(scrapefold, "_walk", AsyncMock(return_value=page()))
    client = s3_cache._client(s3_cache._Config(**config))
    monkeypatch.setattr(client, "put_object", fail)
    monkeypatch.setattr(s3_cache, "_client", lambda config: client)
    cache, _ = s3_cache.lookup(URL, dict(config, pack_size_bytes=1))
    monkeypatch.setattr(cache.stopping, "wait", delays.append)
    result = await scrape(URL, options(config, pack_size_bytes=1))
    release.set()
    wait_until(lambda: "dropped pack" in caplog.text)
    s3_cache._shutdown()
    assert result.text == "accepted"
    assert len(calls) == 10 and threading.current_thread() not in calls
    assert delays == [1, 2, 4, 8, 16, 32, 64, 120, 120]
    assert not objects and "dropped pack" in caplog.text


def wait_until(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_lookup_during_parallel_refresh(store, monkeypatch):
    config, objects, *_ = store
    for name in ("a", "b"):
        objects[f"shared/index/{name}.json"] = b"{}"
    started = threading.Barrier(3)
    release = threading.Event()

    def slow_get(*args):
        started.wait(timeout=5)
        release.wait(5)
        return b"{}"

    monkeypatch.setattr(s3_cache._Cache, "_get", slow_get)
    cache, miss = s3_cache.lookup(URL, config)
    assert miss is None
    try:
        started.wait(timeout=5)
        start = time.monotonic()
        assert s3_cache.lookup(URL, config) == (cache, None)
        assert time.monotonic() - start < 0.5
    finally:
        release.set()
    wait_until(lambda: len(cache.seen) == 2)


def test_local_sidecars_survive_restart(store, tmp_path, monkeypatch):
    config, objects, *_ = store
    config["index_dir"] = tmp_path

    def sidecar(timestamp):
        return json.dumps({URL: {"final_url": URL, "fetched_at": timestamp}}).encode()

    objects["shared/index/old.json"] = sidecar(1)
    first, _ = s3_cache.lookup(URL, config)
    wait_until(lambda: list(tmp_path.glob("*/old.json")))
    s3_cache._shutdown()

    objects["shared/index/new.json"] = sidecar(2)
    get = s3_cache._Cache._get
    calls = []

    def record(self, key):
        calls.append(key)
        return get(self, key)

    monkeypatch.setattr(s3_cache._Cache, "_get", record)
    second, _ = s3_cache.lookup("https://example.org/other", config)
    wait_until(lambda: len(second.seen) == 2)
    assert first is not second
    assert calls == ["shared/index/new.json"]
    assert second.index[URL][1]["fetched_at"] == 2


@pytest.mark.parametrize("blocked", [True, False])
def test_exit_deadline_with_failing_store(blocked):
    script = """
import threading, time, sys
from unittest.mock import MagicMock
from scrapefold import s3_cache, ScrapeResult

class CapacityError(Exception):
    response = {"Error": {"Code": "InsufficientCapacity"}}

entered = threading.Event()
def fail(**kwargs):
    if sys.argv[1] == "True":
        entered.set()
        time.sleep(30)
    raise CapacityError

client = MagicMock()
client.put_object.side_effect = fail
s3_cache._client = lambda config: client
url = "https://example.org"
cache, _ = s3_cache.lookup(url, dict(bucket="example-bucket", shutdown_timeout_s=0.2, pack_size_bytes=1))
wait = cache.stopping.wait
def backoff(delay):
    entered.set()
    return wait(delay)
cache.stopping.wait = backoff
cache.enqueue(url, ScrapeResult(url,"page","page",None,"requests",1))
assert entered.wait(3)
print(time.monotonic(),flush=True)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(blocked)], capture_output=True, check=True, timeout=10
    )
    assert time.monotonic() - float(result.stdout) < 1
    assert (b"shutdown deadline" if blocked else b"dropped pack") in result.stderr
