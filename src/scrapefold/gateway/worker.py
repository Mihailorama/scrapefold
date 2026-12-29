"""One disposable, offline parser. Only the parent can fetch network bytes."""

from __future__ import annotations

import errno
import io
import json
import socket
import sys
import time
from contextlib import redirect_stdout, suppress
from dataclasses import replace
from typing import Any

import httpx

from scrapefold.engines.telegram import TelegramEngine, _fetch_url, _is_telegram
from scrapefold.gateway.network import target
from scrapefold.html_to_text import html_to_both
from scrapefold.mcp_server import _result_payload
from scrapefold.result import ScrapeResult


def isolate() -> None:
    import pyseccomp as seccomp

    # Inherited across exec, including Chromium, WebRTC, QUIC and yt-dlp helpers.
    policy = seccomp.SyscallFilter(seccomp.ALLOW)
    policy.add_rule(
        seccomp.ERRNO(errno.EPERM), "socket", seccomp.Arg(0, seccomp.NE, socket.AF_UNIX)
    )
    policy.add_rule(seccomp.ERRNO(errno.ENOSYS), "io_uring_setup")
    policy.load()


def send(message: dict[str, Any]) -> None:
    assert sys.__stdout__ is not None
    sys.__stdout__.write(json.dumps(message) + "\n")
    sys.__stdout__.flush()


def fetch(url: str, data: bytes | None = None) -> httpx.Response:
    send({"fetch": url, "data": data.decode() if data is not None else None})
    meta = json.loads(sys.stdin.buffer.readline())
    if "error" in meta:
        raise ValueError(meta["error"])
    return httpx.Response(
        meta["status"],
        request=httpx.Request("GET", meta["url"]),
        headers={"content-type": meta["type"]},
        content=sys.stdin.buffer.read(meta["size"]),
    )


def render(document: httpx.Response) -> str:
    from playwright.sync_api import Route, sync_playwright

    first = True

    def intercept(route: Route) -> None:
        nonlocal first
        req = route.request
        if req.method != "GET" or req.resource_type not in {
            "document",
            "script",
            "stylesheet",
            "xhr",
            "fetch",
        }:
            route.abort()
            return
        try:
            if first:
                first = False
                resource = document
            else:
                resource = fetch(req.url)
                if str(resource.url) != req.url:
                    raise ValueError("redirected resource")
            route.fulfill(
                status=resource.status_code,
                content_type=resource.headers["content-type"],
                body=resource.content,
            )
        except ValueError:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            chromium_sandbox=True,
            args=[
                "--disable-quic",
                "--disable-gpu",
                "--js-flags=--max-old-space-size=96",
                "--renderer-process-limit=2",
            ],
        )
        try:
            context = browser.new_context(service_workers="block", accept_downloads=False)
            context.route("**/*", intercept)
            context.route_web_socket("**/*", lambda ws: ws.close())
            page = context.new_page()
            page.goto(str(document.url), timeout=12000, wait_until="domcontentloaded")
            page.wait_for_timeout(1000)
            target(page.url)
            return page.content()
        finally:
            browser.close()


def youtube(url: str) -> ScrapeResult:
    from yt_dlp import YoutubeDL
    from yt_dlp.extractor.youtube import YoutubeIE, YoutubeTabIE
    from yt_dlp.networking import Request, Response
    from yt_dlp.networking.exceptions import TransportError

    class OfflineDL(YoutubeDL):
        def urlopen(self, req: Any) -> Response:
            if isinstance(req, str):
                req = Request(req)
            if req.method not in ("GET", "POST"):
                raise TransportError("unsupported method")
            try:
                reply = fetch(req.url, req.data)
            except ValueError as exc:
                raise TransportError("fetch failed") from exc
            return Response(
                io.BytesIO(reply.content), str(reply.url), dict(reply.headers), reply.status_code
            )

    options = {
        "quiet": True,
        "no_warnings": True,
        "cachedir": False,
        "noplaylist": True,
        "extract_flat": True,
        "playlist_items": "1:5",
        "ignore_no_formats_error": True,
        "skip_download": True,
        "js_runtimes": {},
        "extractor_retries": 0,
    }
    with OfflineDL(options, auto_init=False) as dl:
        dl.add_info_extractor(YoutubeIE())
        dl.add_info_extractor(YoutubeTabIE())
        info = dl.extract_info(url, download=False)
    fields = (
        "id",
        "title",
        "channel",
        "channel_id",
        "description",
        "upload_date",
        "duration",
        "view_count",
        "channel_follower_count",
    )
    meta = {key: info[key] for key in fields if info.get(key) is not None}
    lines = [str(meta[k]) for k in ("title", "channel", "description") if k in meta]
    for tracks in (info.get("subtitles"), info.get("automatic_captions")):
        if not tracks:
            continue
        languages = sorted(tracks, key=lambda lang: (not lang.endswith("-orig"), lang != "en"))
        caption = next(
            (
                t
                for lang in languages
                for t in tracks[lang]
                if t.get("ext") == "json3" and t.get("url")
            ),
            None,
        )
        if caption:
            with suppress(ValueError, KeyError, TypeError):
                events = fetch(caption["url"]).json()["events"]
                transcript = "".join(s["utf8"] for e in events for s in e.get("segs", [])).strip()
                if transcript:
                    meta["transcript"] = transcript
                    lines.append(transcript)
                    break
    text = "\n\n".join(lines)
    return ScrapeResult(url, text, text, None, "yt-dlp", 0, json=meta)


def scrape(url: str, engines: str | None, render_js: bool) -> ScrapeResult:
    host = target(url).host
    if engines == "telegram":
        if not _is_telegram(url):
            raise ValueError("invalid Telegram URL")
        preview = _fetch_url(url)
        return TelegramEngine.parse_preview(url, preview, fetch(preview))
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        return youtube(url)
    response = fetch(url)
    final = str(response.url)
    mime = response.headers["content-type"].split(";")[0].lower()
    engine = "requests"
    if mime in ("text/html", "application/xhtml+xml", ""):
        html = response.text
        if render_js and "<script" in html.lower():
            html = render(response)
            engine = "playwright"
        text, markdown = html_to_both(html, base_url=final)
    elif mime in ("text/plain", "application/json"):
        html = None
        text = markdown = response.text
    else:
        raise ValueError("unsupported media type")
    return ScrapeResult(
        final, text, markdown, html, engine, 0, meta={"status_code": response.status_code}
    )


def main() -> None:
    isolate()
    started = time.monotonic()
    with redirect_stdout(sys.stderr):
        result = scrape(**json.loads(sys.stdin.buffer.readline()))
        result = replace(result, elapsed_ms=int((time.monotonic() - started) * 1000))
        payload = _result_payload(result)
        if len(json.dumps(payload)) > 1_000_000:
            payload = {"error": "result too large"}
        send({"result": payload})


if __name__ == "__main__":
    main()
