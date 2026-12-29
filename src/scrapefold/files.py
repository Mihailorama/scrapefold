"""Raw file downloads from public HTTP(S) URLs."""

from __future__ import annotations

import asyncio
import math
import mimetypes
import re
import unicodedata
from dataclasses import dataclass
from email.message import Message
from email.utils import collapse_rfc2231_value

from scrapefold._network import PublicFetcher

_BINARY = "application/octet-stream"
_OPENXML = "application/vnd.openxmlformats-officedocument."
_OFFICE_PARTS = {
    b"word/document.xml": _OPENXML + "wordprocessingml.document",
    b"xl/workbook.xml": _OPENXML + "spreadsheetml.sheet",
    b"ppt/presentation.xml": _OPENXML + "presentationml.presentation",
}


@dataclass(frozen=True)
class FileResult:
    content: bytes
    content_type: str
    final_url: str
    filename: str


def _content_type(header: str, body: bytes) -> str:
    media_type = header.partition(";")[0].strip().lower()
    if media_type not in ("", _BINARY, "binary/octet-stream", "application/binary", "text/plain"):
        return media_type
    if body.startswith(b"%PDF-"):
        return "application/pdf"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        # ZIP local headers are 30 bytes. Inspect names without expanding the archive.
        for name, mime in _OFFICE_PARTS.items():
            size = len(name).to_bytes(2, "little")
            if re.search(rb"PK\x03\x04.{22}" + size + rb".." + re.escape(name), body, re.DOTALL):
                return mime
        return "application/zip"
    if body.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        for stream, mime in (
            ("WordDocument", "application/msword"),
            ("Workbook", "application/vnd.ms-excel"),
            ("PowerPoint Document", "application/vnd.ms-powerpoint"),
        ):
            if stream.encode("utf-16le") in body:
                return mime
    return media_type or _BINARY


def _basename(name: str) -> str:
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf"))
    return re.sub(r"^[.\s]+", "", name).rstrip()


def _filename(disposition: str, path: str, content_type: str) -> str:
    message = Message()
    message["Content-Disposition"] = disposition
    fallback = ""
    for key, value in message.get_params([], header="Content-Disposition"):
        if key != "filename":
            continue
        # The email parser represents filename* as a (charset, language, value) tuple.
        if isinstance(value, tuple):
            if not value[0] or value[0].lower() not in ("utf-8", "iso-8859-1"):
                continue
            try:
                name = _basename(collapse_rfc2231_value(value, errors="strict"))
            except UnicodeError:
                continue
            if name:
                return name
        else:
            fallback = _basename(value)
    return (
        fallback
        or _basename(path)
        or "download" + (mimetypes.guess_extension(content_type) or ".bin")
    )


async def fetch_file(
    url: str, *, max_bytes: int = 20 * 1024 * 1024, timeout_s: float = 30
) -> FileResult:
    """Download a public file, raising FileTooLargeError on excess wire or decoded bytes."""
    if not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    if not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("timeout_s must be positive and finite")
    async with asyncio.timeout(timeout_s):
        response = await PublicFetcher(max_bytes=max_bytes, timeout_s=timeout_s).fetch(url)
    content_type = _content_type(response.headers["content-type"], response.content)
    filename = _filename(response.headers["content-disposition"], response.url.path, content_type)
    return FileResult(response.content, content_type, str(response.url), filename)
