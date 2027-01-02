"""Find published work addresses and verify mailboxes, free quota first (SCRAPEFOLD-124)."""

from __future__ import annotations

import asyncio
import math
import re
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, replace
from typing import Any

import httpx

from . import leadocean
from .config import setting
from .contacts import _http_fetch, site_contacts
from .identity import canonical_website_domain, company_email_domain
from .search.options import SearchOptions

_HUNTER = "https://api.hunter.io/v2"
_SNOV = "https://api.snov.io"
_ZERO = "https://api.zerobounce.net/v2"


@dataclass(frozen=True)
class EmailAttempt:
    provider: str
    outcome: str
    cost: str = "free"
    credits: float | None = 0


@dataclass(frozen=True)
class EmailResult:
    value: str | None = None
    status: str = "unknown"
    confidence: float | None = None
    provider: str | None = None
    source_url: str | None = None
    attempts: tuple[EmailAttempt, ...] = ()


def _json(response: httpx.Response) -> dict[str, Any]:
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or data.get("error") or data.get("success") is False:
        raise ValueError("Invalid email provider response")
    return data


def _number(value: Any) -> float:
    number = float(value)
    if isinstance(value, bool) or not math.isfinite(number) or number < 0:
        raise ValueError("Invalid credit amount or score")
    return number


def _status(value: str | None, catch_all: bool = False) -> str:
    if catch_all or value in {
        "accept_all",
        "catch_all",
        "catch_all_valid",
        "catch-all",
        "catchall",
    }:
        return "catch_all"
    if value in {"valid", "verified"}:
        return "valid"
    if value in {"invalid", "not_valid"}:
        return "invalid"
    return "unknown"


async def _quota(client: httpx.AsyncClient, name: str, key: str, verify: bool) -> str:
    if name == "hunter":
        account = _json(await client.get(f"{_HUNTER}/account", headers={"X-API-KEY": key}))["data"]
        pools = account["requests"]
        shared = "credits" in pools
        pool = pools["credits" if shared else ("verifications" if verify else "searches")]
        needed = 0.5 if shared and verify else 1
        remaining = (
            _number(pool["remaining"])
            if "remaining" in pool
            else (_number(pool["available"]) - _number(pool["used"]))
        )
        if remaining < needed:
            return "quota_exhausted"
        if account["plan_name"].lower() != "free":
            return "paid_only"
        # Paid packs survive a downgrade. Hunter spends the monthly allocation first.
        limit = 100 if verify and not shared else 50
        if _number(pool["used"]) + needed <= limit:
            return "free"
        return "paid_only"

    if name == "leadocean":
        await leadocean._pace()
        response = await client.get(
            "https://api.leadocean.io/v1/account", headers={"x-api-key": key}
        )
        data = _json(response)["data"]
        records = data["records"]
        needed = 1 if verify else 2
        remaining = _number(records["remaining"])
        if remaining < needed:
            return "quota_exhausted"
        if data["account"]["plan"].lower() != "free":
            return "paid_only"
        # A missing addOn leaves the free share unknown, so it must not default to zero.
        return "free" if remaining - _number(records["addOn"]) >= needed else "paid_only"

    # These balances include purchased credits and don't identify a free allocation.
    if name == "snov":
        response = await client.get(
            f"{_SNOV}/v1/get-balance", headers={"Authorization": f"Bearer {key}"}
        )
        balance = _json(response)["data"]["balance"]
    else:
        response = await client.post(f"{_ZERO}/getcredits", data={"api_key": key})
        balance = _json(response)["Credits"]
        if balance in (-1, "-1"):
            return "error"
    return "quota_exhausted" if _number(balance) < 1 else "quota_unknown"


async def _hunter(
    client: httpx.AsyncClient, key: str, query: dict[str, str]
) -> tuple[EmailResult, float | None]:
    verify = "email" in query
    path = "email-verifier" if verify else "email-finder/found"
    for _ in range(3):
        response = await client.get(f"{_HUNTER}/{path}", params=query, headers={"X-API-KEY": key})
        if response.status_code != 202:
            break
        await asyncio.sleep(1)
    else:
        raise TimeoutError
    data = _json(response)["data"]
    used = response.headers.get("X-Credits-Used")
    credits = _number(used) if used is not None else None
    if not verify and (not data.get("email") or data.get("provenance", "found") != "found"):
        return EmailResult(), credits
    verdict = (data.get("verification") or {}).get("status")
    status = _status(data["status"] if verify else verdict, data.get("accept_all", False))
    if verify and verdict and status == "valid":
        status = _status(verdict)
    sources = data.get("sources") or []
    return EmailResult(
        data["email"],
        status,
        confidence=_number(data["score"]) if data.get("score") is not None else None,
        source_url=sources[0]["uri"] if sources else None,
    ), credits


async def _snov(
    client: httpx.AsyncClient, key: str, query: dict[str, str]
) -> tuple[EmailResult, int]:
    verify = "email" in query
    path = "email-verification" if verify else "emails-by-domain-by-name"
    url = f"{_SNOV}/v2/{path}"
    headers = {"Authorization": f"Bearer {key}"}
    if verify:
        start = await client.post(
            f"{url}/start", headers=headers, params={"emails[]": query["email"]}
        )
    else:
        start = await client.post(f"{url}/start", headers=headers, json={"rows": [query]})
    task = _json(start)["data"]["task_hash"]
    for _ in range(15):
        response = await client.get(f"{url}/result", headers=headers, params={"task_hash": task})
        result = _json(response)
        if result["status"] == "completed":
            break
        if result["status"] != "in_progress":
            raise ValueError("Snov.io task failed")
        await asyncio.sleep(2)
    else:
        raise TimeoutError
    (row,) = result["data"]
    matches = row["result"]
    if not verify and not matches:
        return EmailResult(), 0
    hit = matches if verify else matches[0]
    status = _status(hit["smtp_status"], hit.get("unknown_status_reason") == "catchall")
    value = row["email"] if verify else hit["email"]
    credits = int(status in {"valid", "invalid"}) if verify else len(matches)
    return EmailResult(value, status), credits


async def _zerobounce(
    client: httpx.AsyncClient, key: str, query: dict[str, str]
) -> tuple[EmailResult, int]:
    response = await client.post(f"{_ZERO}/validate", data={"api_key": key, **query})
    data = _json(response)
    catch_all = data.get("catchall_domain") or data.get("sub_status") in {
        "role_based_catch_all",
        "accept_all",
    }
    return EmailResult(data["address"], _status(data["status"], catch_all)), int(
        data["status"] != "unknown"
    )


async def _leadocean(
    client: httpx.AsyncClient, key: str, query: dict[str, str]
) -> tuple[EmailResult, int]:
    ocean = leadocean.LeadOceanClient(key)
    url = None
    if "email" in query:
        person = await ocean.enrich_person(work_email=query["email"])
    else:
        name = f"{query['first_name']} {query['last_name']}"
        page = await ocean._people_page(
            {"q": name, "domain": [query["domain"]]}, SearchOptions(count=1)
        )
        profile = leadocean._profile(page["data"][0]) if page["data"] else None
        if not profile or profile.name.casefold() != name.casefold() or not profile.profile_url:
            return EmailResult(), ocean.records_used
        url = profile.profile_url
        person = await ocean.enrich_person(linkedin_url=url)
    return EmailResult(
        person.work_email or None, _status(person.email_status), source_url=url
    ), ocean.records_used


async def _site(
    client: httpx.AsyncClient, key: str, query: dict[str, str]
) -> tuple[EmailResult, int]:
    domain = query["domain"]
    first, last = query["first_name"].casefold(), query["last_name"].casefold()
    pages = 0

    async def fetch(url: str) -> str:
        nonlocal pages
        body = await _http_fetch(url, 20)
        pages += 1
        return body

    contacts = await site_contacts(domain, fetch=fetch)
    if not pages:  # site_contacts skips failed pages, an unreachable site is not a miss
        raise RuntimeError("Company site could not be read")
    for contact in contacts:
        if contact.kind != "email" or company_email_domain(contact.value) != domain:
            continue
        parts = re.split(r"[._-]", contact.value.split("@")[0].casefold())
        if parts == [first, last] or parts == [last, first]:
            return EmailResult(contact.value, source_url=contact.source_url), 0
    return EmailResult(), 0


_PROVIDERS = {
    "site": ("", _site),
    "hunter": ("HUNTER_API_KEY", _hunter),
    "snov": ("SNOV_CLIENT_ID", _snov),
    "zerobounce": ("ZEROBOUNCE_API_KEY", _zerobounce),
    "leadocean": ("LEADOCEAN_API_KEY", _leadocean),
}


async def _eligible(
    client: httpx.AsyncClient,
    names: list[str],
    verify: bool,
    allow_paid: bool,
    attempts: list[EmailAttempt],
) -> AsyncIterator[tuple[str, str, str]]:
    if not verify and "site" in names:
        yield "site", "", "free"
    paid = []
    for name in names:
        if name == "site" or (name == "zerobounce" and not verify):
            continue
        key = setting(_PROVIDERS[name][0]).strip()
        secret = setting("SNOV_CLIENT_SECRET").strip() if name == "snov" else ""
        if not key or (name == "snov" and not secret):
            attempts.append(EmailAttempt(name, "unavailable"))
            continue
        if name == "snov":
            try:
                auth = await client.post(
                    f"{_SNOV}/v1/oauth/access_token",
                    data={
                        "grant_type": "client_credentials",
                        "client_id": key,
                        "client_secret": secret,
                    },
                )
                key = _json(auth)["access_token"]
            except (httpx.HTTPError, ValueError, KeyError):
                attempts.append(EmailAttempt(name, "error"))
                continue
        try:
            quota = await _quota(client, name, key, verify)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            quota = "quota_unknown"
        if quota == "free":
            yield name, key, "free"
        elif quota in {"quota_unknown", "paid_only"} and allow_paid is True:
            paid.append((name, key, "paid"))
        else:
            attempts.append(EmailAttempt(name, quota))
    for entry in paid:
        yield entry


def _matches(value: str, query: dict[str, str]) -> bool:
    if "email" in query:
        return value.casefold() == query["email"].casefold()
    return _email_domain(value) == query["domain"]


def _email_domain(value: str) -> str | None:
    return company_email_domain(value) if re.fullmatch(r"[^@\s]+@[^@\s]+", value) else None


async def _lookup(
    query: dict[str, str], providers: Iterable[str] | None, allow_paid: bool
) -> EmailResult:
    attempts: list[EmailAttempt] = []
    unsettled: EmailResult | None = None
    verify = "email" in query
    names = list(dict.fromkeys(providers)) if providers is not None else list(_PROVIDERS)
    if set(names) - _PROVIDERS.keys():
        raise ValueError("Unknown email provider")
    async with httpx.AsyncClient(timeout=35) as client:
        async for name, key, cost in _eligible(client, names, verify, allow_paid, attempts):
            try:
                result, credits = await _PROVIDERS[name][1](client, key, query)
                value = result.value
                if value and _matches(value, query):
                    attempts.append(EmailAttempt(name, "hit", cost, credits))
                    result = replace(result, provider=name)
                    if not verify or result.status != "unknown":
                        return replace(result, attempts=tuple(attempts))
                    # An unknown verdict settles nothing: ask the next provider.
                    unsettled = unsettled or result
                    continue
                attempts.append(EmailAttempt(name, "miss", cost, credits))
            except (
                httpx.HTTPError,
                ValueError,
                RuntimeError,
                TimeoutError,
                LookupError,
                TypeError,
                AttributeError,
            ):
                attempts.append(EmailAttempt(name, "error", cost, None))
    return replace(unsettled or EmailResult(), attempts=tuple(attempts))


async def find_email(
    *,
    first_name: str,
    last_name: str,
    domain: str,
    providers: Iterable[str] | None = None,
    allow_paid: bool = False,
) -> EmailResult:
    """Find a work address for this person at this domain, without generating addresses."""
    host = canonical_website_domain(domain)
    if not host or not first_name.strip() or not last_name.strip():
        raise ValueError("Provide a first name, last name and company domain")
    return await _lookup(
        {"first_name": first_name.strip(), "last_name": last_name.strip(), "domain": host},
        providers,
        allow_paid,
    )


async def verify_email(
    email: str, providers: Iterable[str] | None = None, allow_paid: bool = False
) -> EmailResult:
    """Return the first settled verdict for this address, or an unknown one if none settles it."""
    email = email.strip()
    if not _email_domain(email):
        raise ValueError("Provide an email address")
    return await _lookup({"email": email}, providers, allow_paid)
