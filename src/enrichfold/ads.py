"""Opt-in ad library and search reports (SCRAPEFOLD-72)."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from .config import file_settings
from .models import Claim, Entity, Evidence
from .research import ProviderOutput


def advertiser_inn(marking: str) -> str | None:
    """Read a single labelled INN from Yandex's advertiser block, never from an erid."""
    matches = set(
        re.findall(
            r"(?<!\w)инн(?:\s+рекламодателя)?[\s:№-]*([0-9]{10}(?:[0-9]{2})?)(?!\w)", marking, re.I
        )
    )
    return matches.pop() if len(matches) == 1 else None


def _rows(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise ValueError("Expected a list of ad or report records")
    return value


def _query(domain: str | None, keyword: str | None) -> str:
    if bool(domain) == bool(keyword) or not (domain or keyword or "").strip():
        raise ValueError("Provide either domain or keyword")
    return (domain or keyword or "").strip()


def _output(rows: list[dict[str, Any]], source: str) -> ProviderOutput:
    evidence = Evidence(source, datetime.now(timezone.utc).isoformat(), 1.0)  # noqa: UP017 - Enrichfold supports Python 3.10
    return ProviderOutput([Claim("ads", rows, evidence)] if rows else [], usage_units=1)


class AdyntelProvider:
    """One synchronous-response ad library page per call, with original creative fields."""

    def __init__(self, platform: str):
        self.platform = platform

    async def ads(
        self, *, domain: str | None = None, keyword: str | None = None
    ) -> list[dict[str, Any]]:
        query = _query(domain, keyword)
        endpoints = (
            {"meta": "facebook_ad_search", "linkedin": "linkedin-keyword-search"}
            if keyword
            else {
                "meta": "facebook",
                "linkedin": "linkedin",
                "google": "google",
                "tiktok": "tiktok",
            }
        )
        if self.platform not in endpoints:
            raise ValueError("Unsupported Adyntel platform for this query")
        settings = file_settings()
        key, email = settings.get("ADYNTEL_API_KEY"), settings.get("ADYNTEL_EMAIL")
        if not key or not email:
            raise ValueError("Configure ADYNTEL_API_KEY and ADYNTEL_EMAIL in the private env file")
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                "https://api.adyntel.com/" + endpoints[self.platform],
                json={
                    "api_key": key,
                    "email": email,
                    ("keyword" if keyword else "company_domain"): query,
                },
            )
            response.raise_for_status()
            data = response.json()
        if self.platform == "meta":
            return [ad for group in data["results"] for ad in _rows(group)]
        if self.platform == "tiktok":
            return _rows(data["brand_ads"])
        return _rows(data["ads"])

    def research(self, entity: Entity) -> ProviderOutput:
        ids = entity.identifiers
        rows = asyncio.run(self.ads(domain=ids.get("domain"), keyword=ids.get("keyword")))
        return _output(rows, "https://docs.adyntel.com/ad-libraries/" + self.platform)


class KeysSoProvider:
    """Read one Keys.so report page. Each call is explicit and can consume credits."""

    def __init__(self, platform: str = "direct", *, base: str = "msk"):
        self.platform = platform
        self.base = base

    async def _report(self, path: str, **params: str) -> dict[str, Any]:
        token = file_settings().get("KEYSSO_TOKEN")
        if not token:
            raise ValueError("Configure KEYSSO_TOKEN in the private env file")
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(
                "https://api.keys.so/" + path, params=params, headers={"X-Keyso-TOKEN": token}
            )
            response.raise_for_status()
            data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Expected a Keys.so report")
        return data

    async def ads(
        self,
        *,
        domain: str | None = None,
        keyword: str | None = None,
        region: str | None = None,
        ad_type: str | None = None,
    ) -> list[dict[str, Any]]:
        query = _query(domain, keyword)
        if self.platform == "rsya":
            if any("^" in part for part in (query, region or "", ad_type or "")):
                raise ValueError("Invalid Keys.so filter value")
            filters = ["domain=" + query if domain else "titleLIKE" + query]
            if region:
                filters.append("region_name=" + region)
            if ad_type:
                filters.append("type=" + ad_type)
            report = await self._report("report/ads/rsya", filter="^".join(filters))
            return [
                dict(row, advertiser_inn=advertiser_inn(row.get("legal") or ""))
                for row in _rows(report["data"])
            ]
        if self.platform != "direct" or region or ad_type:
            raise ValueError("Use direct with base, or rsya with region and ad_type")
        if domain:
            report = await self._report("report/simple/direct/domain", domain=query, base=self.base)
            return _rows(report["data"])
        report = await self._report(
            "report/simple/keyword_dashboard", keyword=query, base=self.base
        )
        return _rows(report["ads"])

    async def budget(self, domain: str) -> dict[str, Any]:
        """Domain-wide contextual ad estimates, not actual advertiser spend."""
        report = await self._report("report/simple/domain_dashboard", domain=domain, base=self.base)
        return dict(report["adcost"])

    async def organic(self, domain: str) -> list[dict[str, Any]]:
        report = await self._report("report/simple/organic/keywords", domain=domain, base=self.base)
        return _rows(report["data"])

    async def ai_report(self, project_id: int) -> list[dict[str, Any]]:
        if not isinstance(project_id, int) or project_id <= 0:
            raise ValueError("Expected a positive AI tracker project ID")
        report = await self._report(f"ai_tracker/{project_id}/report")
        return _rows(report["data"])

    def research(self, entity: Entity) -> ProviderOutput:
        ids = entity.identifiers
        rows = asyncio.run(self.ads(domain=ids.get("domain"), keyword=ids.get("keyword")))
        return _output(rows, "https://apidoc.keys.so/")
