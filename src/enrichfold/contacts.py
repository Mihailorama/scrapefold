"""Contact details and company requisites from a business's own website (ENRICHFOLD-33).

``site_contacts(url)`` reads the home page plus up to a few contact, legal and
about pages linked from it (``/contacto``, ``/aviso-legal``, ``/impressum`` ...)
and returns every email, phone, social profile, tax/registry ID, legal name and
legal address it finds. Each value keeps the page it came from.

Stdlib-only except the default fetcher, which uses ``httpx`` (the ``search``
extra). Pass ``fetch`` to use your own transport (Scrapefold, a browser, tests).
Extraction is regex-based: it reads what the site prints, it does not verify
that a mailbox exists or that an ID is valid.
"""

from __future__ import annotations

import asyncio
import html
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlparse

Fetch = Callable[[str], Awaitable[str]]

# Pages worth reading besides the home page, by link URL or link text.
_PAGE_HINTS = re.compile(
    r"contact|kontakt|contatt|contato|aviso[-_ ]?legal|legal|impressum|imprint|"
    r"mentions[-_ ]?l[eé]gales|privac|privacidad|about|nosotros|quienes|qui[eé]nes|"
    r"empresa|контакт|реквизит|о[-_ ]компании",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
_EMAIL_JUNK = re.compile(
    r"\.(png|jpe?g|gif|webp|svg|css|js)$|@(\d+x|example\.|sentry|wixpress|domain\.)|^filler@godaddy",
    re.IGNORECASE,
)
_PHONE_TEXT = re.compile(r"(?<![\w+])\+\d[\d\s().-]{7,18}\d")
_SOCIAL = re.compile(
    r"https?://(?:[a-z]{2,3}\.)?(linkedin\.com/(?:company|in|school)/[^/?#\s\"']+|"
    r"instagram\.com/[^/?#\s\"']+|facebook\.com/[^?#\s\"']+|(?:twitter|x)\.com/[^/?#\s\"']+|"
    r"tiktok\.com/@[^/?#\s\"']+|youtube\.com/(?:@|c/|channel/|user/)[^/?#\s\"']+|"
    r"wa\.me/\d+|t\.me/[^/?#\s\"']+|vk\.com/[^/?#\s\"']+)",
    re.IGNORECASE,
)
_SOCIAL_JUNK = re.compile(
    r"/(sharer|share|intent|plugins|dialog|tr|p|reels?|stories|explore|watch|hashtag)(\b|/|\.php)",
    re.IGNORECASE,
)
_TAX_ID = re.compile(
    r"\b(C\.?I\.?F\.?|N\.?I\.?F\.?|VAT(?:\s*(?:No\.?|number|ID))?|USt-?IdNr\.?|P\.?\s?IVA|"
    r"Partita IVA|SIRE[NT]|KvK|ИНН|ОГРН|КПП)\b\s*(?:n[º°o.]*)?[\s.:#-]*"
    r"([A-Z]{0,2}[\s-]?[A-Z]?\d[\d.\s-]{5,14}\d(?:[A-Z](?![A-Z]))?)",
    re.IGNORECASE,
)
_LEGAL_NAME = re.compile(
    r"(?im)^\s*(?:raz[oó]n social|denominaci[oó]n(?: social)?|titular|company name|"
    r"firmenname|firma|наименование)\s*[:：]\s*(.{3,100}?)\s*$"
)
_LEGAL_ADDRESS = re.compile(
    r"(?im)^\s*(?:domicilio(?: social| fiscal)?|direcci[oó]n(?: postal)?|registered "
    r"(?:office|address)|sitz|anschrift|юридический адрес)\s*[:：]\s*(.{6,160}?)\s*$"
)


@dataclass(frozen=True)
class Contact:
    kind: str
    """email, phone, social, company_id, legal_name or legal_address"""
    value: str
    source_url: str
    label: str = ""
    """For company_id: the label printed next to it (CIF, VAT, ИНН ...)."""


class _Page(HTMLParser):
    """Visible text (one line per block) plus every link's href and text."""

    _BLOCK = frozenset({
        "p",
        "div",
        "br",
        "li",
        "tr",
        "td",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "section",
        "footer",
        "header",
        "address",
        "span",
    })

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.cf_emails: list[str] = []
        self._skip = 0
        self._href: str | None = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag in self._BLOCK:
            self.text.append("\n")
        if a.get("data-cfemail"):
            self.cf_emails.append(a["data-cfemail"] or "")
        if tag == "a":
            self._href, self._link_text = a.get("href") or "", []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        if tag in self._BLOCK:
            self.text.append("\n")
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._link_text).strip()))
            self._href = None

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        self.text.append(data)
        if self._href is not None:
            self._link_text.append(data)


def _cf_decode(hexed: str) -> str:
    """Cloudflare email obfuscation: first byte is the XOR key."""
    try:
        key = int(hexed[:2], 16)
        return "".join(
            chr(int(hexed[i : i + 2], 16) ^ key) for i in range(2, len(hexed), 2)
        )
    except ValueError:
        return ""


def _clean_id(value: str) -> str:
    return re.sub(r"[\s.-]", "", value).upper()


def extract_contacts(page_html: str, url: str) -> tuple[list[Contact], list[str]]:
    """Contacts on one page and its links to contact, legal and about pages."""
    parser = _Page()
    parser.feed(page_html)
    text = re.sub(r"[ \t\xa0]+", " ", "".join(parser.text))
    text = re.sub(r"\s*\n\s*", "\n", text)
    found: list[Contact] = []
    links: list[str] = []

    emails = [e for e in (_cf_decode(h) for h in parser.cf_emails) if e]
    emails += _EMAIL.findall(text)
    # Common "info [at] site [dot] com" spelling.
    emails += [
        f"{m[0]}@{m[1]}.{m[2]}"
        for m in re.findall(
            r"([\w.+-]+)\s*[\[(]\s*at\s*[\])]\s*([\w-]+(?:\.[\w-]+)*)\s*[\[(]\s*dot\s*[\])]\s*(\w{2,24})",
            text,
            re.IGNORECASE,
        )
    ]
    for href, link_text in parser.links:
        href = html.unescape(href).strip()
        low = href.lower()
        if low.startswith("mailto:"):
            emails.append(unquote(href[7:].split("?")[0]))
        elif low.startswith("tel:"):
            phone = re.sub(r"[^\d+]", "", unquote(href[4:]))
            if len(phone.lstrip("+")) >= 7:
                found.append(Contact("phone", phone, url))
        elif low.startswith(("http", "/")) or not re.match(r"^[a-z]+:", low):
            absolute = urljoin(url, href)
            if _SOCIAL.match(absolute) and not _SOCIAL_JUNK.search(absolute):
                found.append(Contact("social", absolute.rstrip("/"), url))
            elif _PAGE_HINTS.search(href) or _PAGE_HINTS.search(link_text):
                links.append(absolute)
    for email in emails:
        email = email.strip(".").lower()
        if _EMAIL.fullmatch(email) and not _EMAIL_JUNK.search(email):
            found.append(Contact("email", email, url))
    for phone in _PHONE_TEXT.findall(text):
        found.append(Contact("phone", re.sub(r"[^\d+]", "", phone), url))
    for label, value in _TAX_ID.findall(text):
        cleaned = _clean_id(value)
        if sum(c.isdigit() for c in cleaned) >= 5:
            found.append(Contact("company_id", cleaned, url, label=_clean_id(label)))
    for value in _LEGAL_NAME.findall(text):
        found.append(Contact("legal_name", value.strip(" .,;"), url))
    for value in _LEGAL_ADDRESS.findall(text):
        found.append(Contact("legal_address", value.strip(" .,;"), url))
    return found, links


async def _http_fetch(url: str, timeout_s: float) -> str:
    import httpx

    async with httpx.AsyncClient(
        timeout=timeout_s,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; enrichfold)"},
    ) as client:
        response = await client.get(url)
    if response.status_code >= 400:
        raise RuntimeError(f"HTTP {response.status_code}")
    return response.text


async def site_contacts(
    url: str,
    *,
    fetch: Fetch | None = None,
    max_pages: int = 4,
    timeout_s: float = 20.0,
) -> tuple[Contact, ...]:
    """Contacts from ``url`` and up to ``max_pages - 1`` hinted pages on the same site."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    get = fetch or (lambda u: _http_fetch(u, timeout_s))
    host = urlparse(url).netloc.lower().removeprefix("www.")
    queue, seen = [url], set()
    contacts: dict[tuple[str, str], Contact] = {}
    while queue and len(seen) < max_pages:
        page = queue.pop(0).split("#")[0]
        if page in seen:
            continue
        seen.add(page)
        try:
            body = await get(page)
        except Exception:  # noqa: BLE001, S112 - a dead page is a normal outcome
            continue
        found, links = extract_contacts(body, page)
        for contact in found:
            contacts.setdefault((contact.kind, contact.value), contact)
        if page == url.split("#")[0]:
            queue += [
                link
                for link in links
                if urlparse(link).netloc.lower().removeprefix("www.") == host
            ]
    return tuple(contacts.values())


async def contacts_for(
    websites: Iterable[str],
    *,
    fetch: Fetch | None = None,
    concurrency: int = 8,
    max_pages: int = 4,
    timeout_s: float = 20.0,
) -> dict[str, tuple[Contact, ...]]:
    """``site_contacts`` for many websites at once, keyed by the given URL."""
    sem = asyncio.Semaphore(concurrency)
    unique = list(dict.fromkeys(w for w in websites if w))

    async def one(site: str) -> tuple[Contact, ...]:
        async with sem:
            return await site_contacts(
                site, fetch=fetch, max_pages=max_pages, timeout_s=timeout_s
            )

    results = await asyncio.gather(*(one(s) for s in unique))
    return dict(zip(unique, results))


__all__ = ["Contact", "contacts_for", "extract_contacts", "site_contacts"]
