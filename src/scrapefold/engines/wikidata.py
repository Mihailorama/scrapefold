"""Public Wikidata social media followers (P8687) via the Wikidata Query Service.

GET /sparql parameters
    query    profile URL or property:account ID -> account qualifier and P585
    format   json
    timeout  ScrapeOptions.timeout_s (client side)
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from scrapefold.engines.base import EngineCapabilities, EngineError, ScrapeEngine
from scrapefold.options import ScrapeOptions
from scrapefold.result import ScrapeResult
from scrapefold.social import Profile, follower_result

# The property on the follower statement identifies the account, even when
# an organisation has multiple accounts on the same platform.
_ACCOUNTS = {
    "P2003": ("instagram", "www.instagram.com/", r"[A-Za-z0-9_.]{1,30}"),
    "P2013": ("facebook", "www.facebook.com/", r"[A-Za-z0-9.]+"),
    "P7085": ("tiktok", "www.tiktok.com/@", r"[A-Za-z0-9_.]{1,24}"),
    "P2397": ("youtube", "www.youtube.com/channel/", r"UC[A-Za-z0-9_-]{22}"),
    "P6552": ("twitter", "x.com/i/user/", r"[0-9]+"),
    "P2002": ("twitter", "x.com/", r"[A-Za-z0-9_]{1,15}"),
    "P11245": ("youtube", "www.youtube.com/@", r"[A-Za-z0-9_.-]{1,30}"),
}


def _account(url: str) -> tuple[str, str]:
    prop, _, value = url.partition(":")
    if prop not in _ACCOUNTS:
        parts = urlsplit(url)
        host = parts.netloc.lower().removeprefix("www.")
        host = {"twitter.com": "x.com", "fb.com": "facebook.com"}.get(host, host)
        target = host + parts.path.removesuffix("/")
        if parts.scheme not in ("https", "http"):
            raise ValueError("expected a profile URL or property:ID")
        for candidate, (_, prefix, _) in _ACCOUNTS.items():
            prefix = prefix.removeprefix("www.")
            if target.startswith(prefix):
                prop, value = candidate, target.removeprefix(prefix)
                break
        else:
            raise ValueError("unsupported Wikidata profile URL")
        if value.lower() in {
            "watch",
            "reels",
            "explore",
            "login",
            "home",
            "search",
            "stories",
            "groups",
            "share",
            "i",
        } or value.lower().endswith(".php"):
            raise ValueError("expected a profile URL")
    if not re.fullmatch(_ACCOUNTS[prop][2], value):
        raise ValueError("invalid Wikidata social account")
    return prop, value


def _query(prop: str, value: str) -> str:
    # Only follow handles explicitly paired with an ID on one active statement.
    # An item-level join could return subscribers of a different channel.
    if prop in ("P2002", "P11245"):
        if prop == "P2002":
            prop, name, identifier = "P6552", "ps:P2002", "pq:P6552"
            owner = "P2002"
        else:
            prop, name, identifier = "P2397", "pq:P11245", "ps:P2397"
            owner = "P2397"
        link = f"""
        ?link {name} "{value}" ; {name} ?requested ; {identifier} ?account .
        ?item p:{owner} ?link .
        FILTER NOT EXISTS {{ ?link pq:P582 ?end }}
        FILTER NOT EXISTS {{ ?link wikibase:rank wikibase:DeprecatedRank }}"""
    else:
        # A literal in the triple lets WDQS seek the qualifier directly.
        link = f'?statement pq:{prop} "{value}" ; pq:{prop} ?requested .'
    return f"""SELECT ?item ?requested ?account ?followers ?asOf WHERE {{
        {link}
        ?statement pq:{prop} ?account ; ps:P8687 ?followers ; pqv:P585 ?point .
        ?item p:P8687 ?statement .
        ?point wikibase:timeValue ?asOf ; wikibase:timePrecision 11 ;
            wikibase:timeCalendarModel wd:Q1985727 .
        FILTER NOT EXISTS {{ ?statement wikibase:rank wikibase:DeprecatedRank }}
        FILTER NOT EXISTS {{ ?statement pq:{prop} ?other FILTER(?other != ?account) }}
        FILTER NOT EXISTS {{ ?statement pqv:P585 ?another FILTER(?another != ?point) }}
    }}"""


def _latest(rows: list[dict[str, Any]], prop: str, value: str) -> Profile:
    platform, target, _ = _ACCOUNTS[prop]
    id_prop = {"P2002": "P6552", "P11245": "P2397"}.get(prop, prop)
    matches = {}
    identities = set()
    today = datetime.now(UTC).date()
    for row in rows:
        item = row["item"]["value"]
        account = row["account"]["value"]
        if (
            row["requested"]["value"] != value
            or not re.fullmatch(_ACCOUNTS[id_prop][2], account)
            or (id_prop == prop and account != value)
            or not re.fullmatch(r"https?://www\.wikidata\.org/entity/Q[1-9][0-9]*", item)
        ):
            raise ValueError("Wikidata account mismatch")
        identities.add((item, account))
        stamp = row["asOf"]["value"]
        count = row["followers"]["value"]
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT00:00:00Z", stamp) or not re.fullmatch(
            r"[0-9]+", count
        ):
            raise ValueError("invalid Wikidata date or quantity")
        day = date.fromisoformat(stamp[:10])
        if day > today:
            raise ValueError("future Wikidata date")
        matches[day, int(count)] = row
    if not matches or len(identities) != 1:
        raise ValueError("missing or ambiguous Wikidata account")
    day, followers = max(matches)
    if sum(d == day for d, _ in matches) != 1:
        raise ValueError("conflicting Wikidata counts")
    entity = matches[day, followers]["item"]["value"].rsplit("/", 1)[1]
    return Profile(
        platform=platform,
        handle=value,
        url=f"https://{target}{value}",
        followers=followers,
        followers_as_of=day.isoformat(),
        followers_source=f"https://www.wikidata.org/wiki/{entity}#P8687",
        raw=matches[day, followers],
    )


class WikidataEngine(ScrapeEngine):
    NAME = "wikidata"
    CAPABILITIES = EngineCapabilities(requires_api_key=False, site_classified=True)
    SUPPORTED_OPTIONS = frozenset({"timeout_s"})

    async def _fetch(self, url: str, opts: ScrapeOptions) -> ScrapeResult:
        prop, value = _account(url)
        async with httpx.AsyncClient(timeout=opts.timeout_s) as client:
            response = await client.get(
                "https://query.wikidata.org/sparql",
                params={"query": _query(prop, value), "format": "json"},
                headers={"User-Agent": "ScrapefoldBot/1.0 (https://scrapefold.com/)"},
            )
        if response.status_code != 200:
            raise EngineError.from_response(
                self.NAME, response, f"Wikidata HTTP {response.status_code}"
            )
        data = response.json()
        if "error" in data:
            raise EngineError(self.NAME, "Wikidata query failed")
        profile = _latest(data["results"]["bindings"], prop, value)
        return follower_result(self.NAME, url, [profile])
