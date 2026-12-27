"""Unified result type returned by every scrape engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class ScrapeAttempt:
    """One engine outcome in router order, including retries and the winner."""

    engine: str
    kind: str
    status_code: int | None = None
    message: str = ""


@dataclass(frozen=True)
class ScrapeResult:
    """Outcome of a single scrape call.

    Every engine returns this exact shape. Each format slot is populated
    independently of the others:

    - ``text`` and ``markdown`` are always filled (post-converted from
      whichever native form the engine returned).
    - ``html`` is filled when the engine produced HTML; ``None`` otherwise.
    - ``json`` is filled by engines that return *structured* data natively
      (Firecrawl ``/extract``, AnySite endpoints, Apify actors). Free-form
      scraping engines leave it ``None``.

    Callers can pick the format they need:

        res.text        # always available
        res.markdown    # always available
        res.html        # may be None
        res.json        # may be None
        res.screenshot_b64  # may be None (only set when opts.take_screenshot)
    """

    url: str
    """The final URL after any redirects."""

    text: str
    """Clean plain text — no tags, no markdown. Always populated."""

    markdown: str
    """Markdown rendering — either engine-native or post-converted. Always populated."""

    html: str | None
    """Raw HTML when the engine produced HTML; ``None`` when markdown-only."""

    engine: str
    """Name of the engine that produced this result (e.g. ``"scrapling"``)."""

    elapsed_ms: int
    cost_usd: float = 0.0
    """Estimated USD cost of the call. ``0.0`` for free / local engines."""

    json: dict[str, Any] | list[Any] | None = None
    """Native structured data, if the engine returned any.

    Set by engines whose primary output is structured (Firecrawl ``/extract``,
    AnySite, Apify, vendor schema-extract endpoints). Free-form HTML/markdown
    engines leave this ``None``."""

    screenshot_b64: str | None = None

    social: Any = None
    """Normalized social entity / entities, when an engine recognised the
    payload as social-media data: a :class:`scrapefold.social.Profile`,
    :class:`~scrapefold.social.Post`, :class:`~scrapefold.social.Comment`, or a
    list of them. Best-effort convenience view over ``json`` — the raw vendor
    payload always remains in ``json`` (and on each entity's ``.raw``).
    ``None`` for non-social or unrecognised results. Typed ``Any`` to keep
    ``result`` import-light; see ``scrapefold.social`` for the concrete types."""

    meta: dict[str, Any] = field(default_factory=dict)
    """Engine-specific extras (HTTP status, response headers, page title, …)."""

    failures: list[str] = field(default_factory=list)
    """Names of engines tried before this one succeeded, with reason."""

    links: list[str] = field(default_factory=list)
    """Deduplicated absolute HTTP(S) page links in source order (SCRAPEFOLD-23).

    External links require ``include_external_links=True``. ``include_links=False``
    leaves this empty; neither option changes the crawler's scope.
    """

    attempts: list[ScrapeAttempt] = field(default_factory=list)
    """Structured router outcomes. Direct engine calls leave this empty."""

    @property
    def status_code(self) -> int | None:
        """HTTP status code stored under ``meta["status_code"]`` by the engine."""
        code = self.meta.get("status_code")
        return code if isinstance(code, int) else None

    def copy_too_old(self, days: int | None) -> bool:
        stamp = self.meta.get("copy_date")
        if days is None or not stamp or self.meta.get("content_source") not in {"index", "archive"}:
            return False
        try:
            value = str(stamp)
            date = (
                datetime.strptime(value, "%Y%m%d%H%M%S")
                if value.isdigit() and len(value) == 14
                else datetime.fromisoformat(value)
            )
        except ValueError:
            return False
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return (datetime.now(UTC) - date).total_seconds() > days * 86400

    def is_empty(self) -> bool:
        return (
            not self.text.strip()
            and not self.markdown.strip()
            and not self.html
            and self.json is None
            and not self.screenshot_b64
        )

    def get_format(self, fmt: str) -> Any:
        """Return the result in the requested format, or ``None`` if unavailable.

        ``fmt`` must be one of ``"text"``, ``"markdown"``, ``"html"``, ``"json"``.
        """
        if fmt == "text":
            return self.text
        if fmt == "markdown":
            return self.markdown
        if fmt == "html":
            return self.html
        if fmt == "json":
            return self.json
        raise ValueError(f"unknown format {fmt!r}; expected one of text|markdown|html|json")


__all__ = ["ScrapeAttempt", "ScrapeResult"]
