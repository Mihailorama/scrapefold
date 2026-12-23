"""INN lookup with independent, field-level evidence (SCRAPEFOLD-72)."""

from __future__ import annotations

import asyncio
import re
from abc import ABC, abstractmethod
from datetime import datetime, timezone

import httpx

from .config import setting
from .models import Claim, Entity, Evidence
from .research import ProviderOutput

_FIELDS = {"name", "inn", "ogrn", "okved", "director", "headcount", "revenue"}


def _validate(inn: str) -> None:
    if not re.fullmatch(r"[0-9]{10}(?:[0-9]{2})?", inn):
        raise ValueError("Expected a 10 or 12 digit INN")


def _claims(url: str, **fields: str | None) -> list[Claim]:
    source = Evidence(url, datetime.now(timezone.utc).isoformat(), 1.0)  # noqa: UP017 - Enrichfold supports Python 3.10
    return [
        Claim(k, v, source)
        for k, v in fields.items()
        if isinstance(v, str) and v.strip() and "░" not in v
    ]


class _CompanyProvider(ABC):
    @abstractmethod
    async def lookup(self, inn: str) -> list[Claim]: ...

    def research(self, entity: Entity) -> ProviderOutput:
        return ProviderOutput(asyncio.run(self.lookup(entity.identifiers["inn"])), usage_units=1)


class EgrulProvider(_CompanyProvider):
    """Public FNS search. Only accept an exact match, never a similar name."""

    async def lookup(self, inn: str) -> list[Claim]:
        _validate(inn)
        origin = "https://egrul.nalog.ru"
        async with httpx.AsyncClient(timeout=20) as client:
            start = await client.post(origin + "/", data={"query": inn})
            start.raise_for_status()
            token = start.json().get("t")
            if not isinstance(token, str) or not re.fullmatch("[a-zA-Z0-9_-]+", token):
                raise ValueError("EGRUL search token unavailable")
            for attempt in range(3):
                if attempt:
                    await asyncio.sleep(0.5)
                response = await client.get(f"{origin}/search-result/{token}")
                response.raise_for_status()
                result = response.json()
                if result.get("status") != "wait":
                    break
        for row in result["rows"]:
            if row.get("i") == inn:
                return _claims(
                    f"{origin}/index.html?query={inn}",
                    inn=inn,
                    name=row.get("n"),
                    ogrn=row.get("o"),
                )
        return []


class RusprofileProvider(_CompanyProvider):
    """Read public, unmasked values on the matching Rusprofile card."""

    async def lookup(self, inn: str) -> list[Claim]:
        _validate(inn)
        origin = "https://www.rusprofile.ru"
        async with httpx.AsyncClient(timeout=20) as client:
            search = await client.get(
                origin + "/ajax.php", params={"action": "search", "query": inn}
            )
            search.raise_for_status()
            results = search.json()
            for item in results["ul" if len(inn) == 10 else "ip"]:
                if item.get("inn") != inn:
                    continue
                path = item["url"]
                if not re.fullmatch(r"/(?:id|ip)/[0-9]+/?", path):
                    raise ValueError("Unexpected Rusprofile card URL")
                page = await client.get(origin + path)
                page.raise_for_status()
                return self.parse(inn, str(page.url), page.text)
        return []

    @staticmethod
    def parse(inn: str, url: str, html: str) -> list[Claim]:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")

        def text(selector: str) -> str:
            node = soup.select_one(selector)
            return node.get_text(" ", strip=True) if node else ""

        if text("#clip_inn") != inn:
            return []
        values = {}
        for label in soup.select(".company-info__title"):
            node = label.find_next_sibling(class_="company-info__text")
            if node is None or node.select_one(".under_mask"):
                continue
            title = label.get_text(strip=True)
            content = node.get_text(" ", strip=True)
            if title.startswith("Основной вид"):
                code = re.search(r"\b[0-9]{2}(?:\.[0-9]{1,2}){1,2}\b", content)
                if code:
                    values["okved"] = code[0]
            elif title.startswith("Среднесписочная"):
                count = re.match(r"[0-9][0-9\s]*", content)
                if count:
                    values["headcount"] = "".join(count[0].split())
        for tile in soup.select(".finance-col"):
            heading = tile.select_one(".tab-opener")
            if (
                heading
                and heading.get_text(strip=True) == "Выручка"
                and not tile.select_one(".under_mask")
            ):
                values["revenue"] = " ".join(
                    n.get_text(strip=True) for n in tile.select(".num, .num-text")
                )
                break
        return _claims(
            url,
            inn=inn,
            ogrn=text("#clip_ogrn"),
            name=text("#clip_name-long"),
            director=text(".company-info__ceo-name"),
            **values,
        )


class KonturFocusProvider(_CompanyProvider):
    """Kontur.Focus requisites. Do not send the key to HTTPX's URL logger."""

    async def lookup(self, inn: str) -> list[Claim]:
        _validate(inn)
        key = setting("KONTUR_FOCUS_API_KEY")
        if not key:
            raise ValueError(
                "Configure KONTUR_FOCUS_API_KEY in the environment or private env file"
            )
        url = "https://focus-api.kontur.ru/api3/req"
        request = httpx.Request(
            "GET",
            url,
            params={"inn": inn, "key": key},
            extensions={"timeout": httpx.Timeout(20).as_dict()},
        )
        async with httpx.AsyncHTTPTransport() as transport:
            try:
                response = await transport.handle_async_request(request)
                try:
                    if response.status_code != 200:
                        raise ValueError(f"Kontur HTTP {response.status_code}")
                    await response.aread()
                    rows = response.json()
                finally:
                    await response.aclose()
            except httpx.HTTPError:
                raise ValueError("Kontur request failed") from None
        for row in rows:
            if row["inn"] == inn:
                company = row.get("UL") or {}
                heads = company.get("heads") or []
                return _claims(
                    f"{url}?inn={inn}",
                    inn=inn,
                    ogrn=row.get("ogrn"),
                    name=(company.get("legalName") or {}).get("full"),
                    director=heads[0].get("fio") if len(heads) == 1 else None,
                )
        return []


async def company_card(inn: str) -> ProviderOutput:
    """Fill missing fields in source order. Never replace a higher priority observation."""
    _validate(inn)
    providers: list[_CompanyProvider] = [EgrulProvider(), RusprofileProvider()]
    claims: dict[str, Claim] = {}
    errors = {}
    if setting("KONTUR_FOCUS_API_KEY"):
        providers.append(KonturFocusProvider())
    for provider in providers:
        if claims.keys() >= _FIELDS:
            break
        if (
            isinstance(provider, KonturFocusProvider)
            and {"name", "director", "ogrn"} <= claims.keys()
        ):
            break
        try:
            for claim in await provider.lookup(inn):
                claims.setdefault(claim.field, claim)
        except (ValueError, httpx.HTTPError, KeyError, TypeError, AttributeError) as exc:
            errors[type(provider).__name__] = type(exc).__name__
    return ProviderOutput(tuple(claims.values()), metadata=errors)
