"""Opt-in LeadOcean v1 people and company data (SCRAPEFOLD-105)."""

from __future__ import annotations

import os
import re
from asyncio import sleep
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Any

import httpx

from .identity import canonical_website_domain, company_email_domain, is_free_email_domain
from .search.options import SearchOptions
from .search.people import PersonProfile, _profile_url

# Search fan-out creates fresh clients. Share the five starts/second across them.
_lock = Lock()
_next_start = 0.0


async def _pace() -> None:
    global _next_start
    while True:
        with _lock:
            now = monotonic()
            delay = _next_start - now
            if delay <= 0:
                _next_start = now + 0.2
                return
        await sleep(delay)


@dataclass(frozen=True)
class LeadOceanPerson:
    work_email: str
    email_status: str
    phones: tuple[str, ...]
    company: str
    title: str


def _filters(role: str, company: str, location: str, keywords: str, query: str) -> dict[str, Any]:
    fields = {"title": role, "companyName": company, "city": location, "keywords": keywords}
    filters: dict[str, Any] = {k: [v.strip()] for k, v in fields.items() if v.strip()}
    if query.strip():
        filters["q"] = query.strip()
    if not filters:
        raise ValueError("Provide a role, company, location or keywords")
    return filters


def _current(contact: dict[str, Any]) -> dict[str, Any]:
    return (contact.get("contact_current_experiences") or [{}])[0]


def _profile(row: dict[str, Any]) -> PersonProfile:
    profile = row.get("profile_data") or {}
    job = _current(row.get("contact_data") or {})
    address = profile.get("profile_address") or {}
    if isinstance(address, dict):
        address = ", ".join(
            filter(None, (address.get(k) for k in ("city", "state", "country_code")))
        )
    return PersonProfile(
        name=profile.get("profile_full_name") or "",
        headline=job.get("job_title") or profile.get("profile_headline") or "",
        company=job.get("company_name") or "",
        location=address,
        profile_url=_profile_url(profile.get("profile_url") or ""),
        engine="leadocean",
        snippet=profile.get("profile_summary") or profile.get("profile_headline") or "",
    )


class LeadOceanClient:
    """One-page lookups. records_used accumulates billed records across calls."""

    def __init__(self, api_key: str | None = None) -> None:
        key = (api_key or os.getenv("LEADOCEAN_API_KEY") or "").strip()
        if not key:
            raise ValueError("Set LEADOCEAN_API_KEY or pass api_key")
        self._headers = {"x-api-key": key}
        self.records_used = 0

    async def _post(self, path: str, body: dict[str, Any], timeout: float = 30) -> dict[str, Any]:
        global _next_start
        async with httpx.AsyncClient(
            base_url="https://api.leadocean.io/v1/", headers=self._headers, timeout=timeout
        ) as client:
            for attempt in range(3):
                await _pace()
                response = await client.post(path, json=body)
                if response.status_code != 429:
                    break
                from scrapefold.crawler.throttle import retry_after

                headers = response.headers
                delay = retry_after(429, headers.get("Retry-After", "")) or 2**attempt
                if (
                    headers.get("X-Quota-State") in ("paced", "over-limit")
                    or "X-Key-Limit-Reset" in headers
                    or delay > timeout
                ):
                    raise RuntimeError(f"LeadOcean HTTP 429, retry after {delay:g}s")
                with _lock:
                    _next_start = max(_next_start, monotonic() + delay)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or result.get("success") is not True:
            raise ValueError("Invalid LeadOcean response")
        meta = result.get("meta")
        if not isinstance(meta, dict):
            raise ValueError("Missing LeadOcean response metadata")
        credits = meta.get("credits")
        if type(credits) is not int or credits < 0:
            raise ValueError("Invalid LeadOcean meta.credits")
        self.records_used += credits
        data = result.get("data")
        if path.endswith("/search"):
            if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
                raise ValueError("Invalid LeadOcean search data")
        elif not isinstance(data, dict):
            raise ValueError("Invalid LeadOcean data")
        if meta.get("unsupportedFilters"):
            raise ValueError(f"Unsupported LeadOcean filters: {meta['unsupportedFilters']}")
        return result

    async def count_people(
        self,
        *,
        role: str = "",
        company: str = "",
        location: str = "",
        keywords: str = "",
        query: str = "",
        opts: SearchOptions | None = None,
    ) -> dict[str, Any]:
        """Free sizing. Keep totalIsExact and any withheld-total notice alongside total."""
        opts = opts or SearchOptions()
        filters = _filters(role, company, location, keywords, query)
        result = await self._people_page(filters, opts, count_only=True)
        if (
            result["meta"].get("countOnly") is not True
            or result["meta"]["credits"]
            or result["data"]
        ):
            raise ValueError("Expected a LeadOcean count-only response")
        return result["meta"]

    async def search_people(
        self,
        *,
        role: str = "",
        company: str = "",
        location: str = "",
        keywords: str = "",
        query: str = "",
        opts: SearchOptions | None = None,
    ) -> list[PersonProfile]:
        """PeopleSearchProvider with city as location and profile keywords."""
        filters = _filters(role, company, location, keywords, query)
        result = await self._people_page(filters, opts or SearchOptions())
        return [_profile(row) for row in result["data"]]

    async def _people_page(
        self, filters: dict[str, Any], opts: SearchOptions, *, count_only: bool = False
    ) -> dict[str, Any]:
        if count_only:
            filters.update(count=True, limit=1)
        elif opts.count > 0:
            filters["limit"] = min(opts.count, 100)
        else:
            raise ValueError("Expected a positive count")
        if opts.country:
            filters["country"] = [opts.country.upper()]
        return await self._post("people/search", filters, opts.timeout_s)

    async def enrich_person(
        self, *, linkedin_url: str = "", work_email: str = ""
    ) -> LeadOceanPerson:
        """Reveal only the current work address and its own status, plus phones and role."""
        linkedin_url, work_email = linkedin_url.strip(), work_email.strip()
        domain = company_email_domain(work_email)
        if linkedin_url and not work_email and _profile_url(linkedin_url):
            identifier = {"linkedin_url": linkedin_url}
        elif (
            not linkedin_url
            and domain
            and not is_free_email_domain(domain)
            and re.fullmatch(r"[^@\s]+@[^@\s]+", work_email)
        ):
            identifier = {"email": work_email}
        else:
            raise ValueError("Provide one LinkedIn profile URL or work email")
        result = await self._post("people/enrich", {**identifier, "reveal_email": True})
        contact = result["data"].get("contact_data") or {}
        job = _current(contact)
        emails = contact.get("contact_emails") or []
        works = [e for e in emails if e.get("type") == "work" and e.get("email")]
        # A person can have several work addresses: the requested one wins over the first.
        work: dict[str, Any] = next(
            (e for e in works if e["email"].casefold() == work_email.casefold()),
            works[0] if works else {},
        )
        phones = contact.get("contact_phones") or []
        return LeadOceanPerson(
            work_email=work.get("email") or "",
            email_status=work.get("status") or "",
            phones=tuple(p["phone"] for p in phones if p.get("phone")),
            company=job.get("company_name") or "",
            title=job.get("job_title") or "",
        )

    async def enrich_company(self, domain: str) -> dict[str, Any]:
        domain = canonical_website_domain(domain) or ""
        if not domain:
            raise ValueError("Provide a company domain")
        return (await self._post("companies/enrich", {"domain": domain}))["data"]

    async def search_companies(self, *, limit: int = 10, **filters: Any) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("Expected a limit between 1 and 100")
        return (await self._post("companies/search", {**filters, "limit": limit}))["data"]

    async def count_companies(self, **filters: Any) -> dict[str, Any]:
        """Free total and facets for the same native filters as search_companies."""
        return (await self._post("companies/count", filters))["data"]
