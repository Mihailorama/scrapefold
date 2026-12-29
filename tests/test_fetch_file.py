"""Offline checks for raw file downloads."""

from __future__ import annotations

import asyncio
import gzip
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest
from pytest_httpx import IteratorStream

from scrapefold import FileResult, FileTooLargeError, fetch_file

PUBLIC = "93.184.216.34"
URL = f"https://{PUBLIC}/"


async def test_redirect_uses_final_url_and_path(httpx_mock):
    httpx_mock.add_response(
        status_code=302, headers={"Location": "/dir/a%20file.pdf?version=1"}, content=b"ignored"
    )
    httpx_mock.add_response(
        headers={"Content-Type": "Application/PDF; charset=binary"}, content=b"raw"
    )
    assert await fetch_file(URL + "old", max_bytes=3) == FileResult(
        b"raw", "application/pdf", URL + "dir/a%20file.pdf?version=1", "a file.pdf"
    )


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ('attachment; filename="a; b.txt"', "a; b.txt"),
        ("inline; filename=default; filename*=UTF-8'en'caf%C3%A9.txt", "café.txt"),
        ("attachment; filename*=iso-8859-1''caf%E9; filename=other", "café"),
        (r'attachment; filename="..\folder/..\...name.txt"', "name.txt"),
        ("attachment; filename*=UTF-8''%2F..%5C%00.%20.%0Abad%7F%E2%80%AE.txt", "bad.txt"),
        ("attachment; filename=default; filename*=UTF-8''%FF", "default"),
        ('attachment; filename="..."', "path.txt"),
    ],
)
async def test_disposition(httpx_mock, header, expected):
    httpx_mock.add_response(headers={"Content-Disposition": header})
    assert (await fetch_file(URL + "%2E%5C..path%00.txt")).filename == expected


@pytest.mark.parametrize(
    ("body", "header", "mime", "extension"),
    [
        (b"%PDF-1.6", "", "application/pdf", ".pdf"),
        (b"\x89PNG\r\n\x1a\n", "application/octet-stream", "image/png", ".png"),
        (b"\xff\xd8\xff", "binary/octet-stream", "image/jpeg", ".jpg"),
        (b"PK\x05\x06", "", "application/zip", ".zip"),
        (b"unknown", "", "application/octet-stream", ".bin"),
        (b"%PDF-", "text/csv; charset=utf-8", "text/csv", ".csv"),
    ],
)
async def test_signature_and_default_name(httpx_mock, body, header, mime, extension):
    httpx_mock.add_response(headers={"Content-Type": header} if header else {}, content=body)
    result = await fetch_file(URL)
    assert result.content_type == mime
    assert result.filename == "download" + extension


@pytest.mark.parametrize(
    ("entry", "suffix", "extension"),
    [
        ("word/document.xml", "wordprocessingml.document", "docx"),
        ("xl/workbook.xml", "spreadsheetml.sheet", "xlsx"),
        ("ppt/presentation.xml", "presentationml.presentation", "pptx"),
    ],
)
async def test_office_zip(httpx_mock, entry, suffix, extension):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("[Content_Types].xml", b"")
        archive.writestr(entry, b"")
    httpx_mock.add_response(content=data.getvalue())
    result = await fetch_file(URL)
    assert result.content_type == "application/vnd.openxmlformats-officedocument." + suffix
    assert result.filename == "download." + extension


@pytest.mark.parametrize(
    ("stream", "mime"),
    [
        ("WordDocument", "application/msword"),
        ("Workbook", "application/vnd.ms-excel"),
        ("PowerPoint Document", "application/vnd.ms-powerpoint"),
    ],
)
async def test_legacy_office(httpx_mock, stream, mime):
    body = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + stream.encode("utf-16le")
    httpx_mock.add_response(content=body)
    assert (await fetch_file(URL)).content_type == mime


async def test_ordinary_zip(httpx_mock):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("word/document.xml.bak", b"xl/workbook.xml")
    httpx_mock.add_response(content=data.getvalue())
    assert (await fetch_file(URL)).content_type == "application/zip"


async def test_stops_reading_at_limit(httpx_mock):
    def chunks():
        yield b"abc"
        yield b"d"
        pytest.fail("read past the limit")

    httpx_mock.add_response(stream=IteratorStream(chunks()))
    with pytest.raises(FileTooLargeError, match="3 bytes"):
        await fetch_file(URL, max_bytes=3)


async def test_gzip_limit(httpx_mock):
    body = b"x" * 1000
    for limit in (1000, 999):
        httpx_mock.add_response(
            headers={"Content-Encoding": "gzip"}, stream=IteratorStream([gzip.compress(body)])
        )
        if limit == 1000:
            assert (await fetch_file(URL, max_bytes=limit)).content == body
        else:
            with pytest.raises(FileTooLargeError, match="999 bytes"):
                await fetch_file(URL, max_bytes=limit)


@pytest.mark.parametrize("status", [403, 404, 500])
async def test_http_error_without_escalation(httpx_mock, status):
    httpx_mock.add_response(status_code=status)
    with pytest.raises(httpx.HTTPStatusError) as error:
        await fetch_file(URL)
    assert error.value.response.status_code == status
    assert str(error.value) == f"HTTP {status} for {URL}"
    assert str(error.value.request.url) == URL


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "10.1.2.3", "[fe80::1]", "169.254.169.254", "168.63.129.16"]
)
async def test_refused_before_connect_and_after_redirect(httpx_mock, host):
    private = f"http://{host}/"
    with pytest.raises(ValueError, match="non-public"):
        await fetch_file(private)
    httpx_mock.add_response(status_code=302, headers={"Location": private})
    with pytest.raises(ValueError, match="non-public"):
        await fetch_file(URL)
    assert len(httpx_mock.get_requests()) == 1


async def test_pins_dns_and_rechecks_same_host_redirect(monkeypatch, httpx_mock):
    answers = iter([[PUBLIC], [PUBLIC, "::1"]])

    async def resolve(host, port, **kwargs):
        assert host == "file.test."
        return [(None, None, None, "", (ip, port)) for ip in next(answers)]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    httpx_mock.add_response(status_code=302, headers={"Location": "/next"})
    with pytest.raises(ValueError, match="DNS"):
        await fetch_file("https://file.test/")
    (request,) = httpx_mock.get_requests()
    assert request.url.host == PUBLIC
    assert request.headers["host"] == request.extensions["sni_hostname"] == "file.test"


async def test_timeout_includes_dns(monkeypatch):
    async def stall(*args, **kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", stall)
    with pytest.raises(TimeoutError):
        await fetch_file("https://file.test/", timeout_s=0.01)


@pytest.mark.parametrize(
    "kwargs", [{"max_bytes": 0}, {"timeout_s": -1}, {"timeout_s": float("nan")}]
)
async def test_invalid_budget(kwargs, httpx_mock):
    with pytest.raises(ValueError):
        await fetch_file(URL, **kwargs)
