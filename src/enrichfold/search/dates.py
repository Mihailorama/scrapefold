"""Normalize absolute publication dates supplied by search providers."""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


def parse_date(value: object) -> str | None:
    """Keep the provider's calendar day. Relative ages have no reliable date."""
    if not isinstance(value, str) or not (value := value.strip()):
        return None
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except ValueError:
        pass
    # Tavily can return an RFC date. Google also shows dates like "Feb 4, 2026".
    try:
        dated = value if ":" in value else f"{value} 00:00:00"
        return parsedate_to_datetime(dated).date().isoformat()
    except (ValueError, OverflowError):
        return None


def unix_date(seconds: object) -> str | None:
    """Convert a social post's Unix timestamp to its UTC publication day."""
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
        return None
    try:
        return datetime.fromtimestamp(seconds, UTC).date().isoformat()
    except (OSError, OverflowError, ValueError):
        return None
