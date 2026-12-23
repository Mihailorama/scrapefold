"""Mask API keys in errors and omit URL queries from HTTP request logs.

httpx logs every request at INFO as ``HTTP Request: GET <full url> ...``; for
Scrapingdog and other vendors that take the key as ``?api_key=...`` that line
would carry the secret. A filter on the ``httpx`` logger omits query strings,
including signed screenshot URL parameters.
"""

from __future__ import annotations

import logging
import re

_SECRET_PARAM = re.compile(
    r"(?i)([?&](?:api_key|apikey|api-key|access_key|access_token|token|key)=)[^&\s\"']+"
)
_URL_QUERY = re.compile(r"(https?://[^\s?\"']+)\?[^\s\"']*", re.IGNORECASE)


def mask_secrets(text: str) -> str:
    """Return ``text`` with API-key query parameter values replaced by ``***``."""
    return _SECRET_PARAM.sub(r"\1***", text)


class _MaskSecretParams(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        # Screenshot CDN query strings can contain credentials under vendor-specific names.
        masked = _URL_QUERY.sub(r"\1?[redacted]", mask_secrets(message))
        if masked != message:
            record.msg, record.args = masked, None
        return True


def install() -> None:
    """Attach the filter to the httpx logger once (idempotent)."""
    httpx_logger = logging.getLogger("httpx")
    if not any(isinstance(f, _MaskSecretParams) for f in httpx_logger.filters):
        httpx_logger.addFilter(_MaskSecretParams())
