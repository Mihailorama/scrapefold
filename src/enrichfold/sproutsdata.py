"""SproutsData entity lookups for the synchronous ResearchEngine (SCRAPEFOLD-74)."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from typing import Any

import httpx

from .models import Claim, Entity
from .research import ProviderOutput


class SproutsDataProvider:
    """Map confirmed lookup records to caller-defined claims, keeping the receipt on misses."""

    def __init__(
        self,
        map_results: Callable[[Entity, tuple[Mapping[str, Any], ...]], Iterable[Claim]],
        *,
        api_key: str | None = None,
        timeout: float = 30,
    ) -> None:
        self._key = (api_key or os.getenv("SPROUTS_API_KEY", "")).strip()
        if not self._key:
            raise ValueError("SproutsDataProvider requires SPROUTS_API_KEY or api_key")
        self._map_results = map_results
        self._timeout = timeout

    def research(self, entity: Entity) -> ProviderOutput:
        endpoint = "companies" if entity.kind == "company" else "people"
        for field in ("sprouts_id", "id", "linkedin_url", "li_url", "domain"):
            value = entity.identifiers.get(field)
            if value and (field != "domain" or entity.kind == "company"):
                break
        else:
            raise ValueError("Expected a SproutsData id, LinkedIn URL or company domain")
        by = {"sprouts_id": "id", "linkedin_url": "li_url"}.get(field, field)
        response = httpx.post(
            f"https://api.sproutsdata.ai/v1/entities/{endpoint}",
            json={"by": by, "ids": [value]},
            headers={"X-API-Key": self._key},
            timeout=self._timeout,
        )
        response.raise_for_status()
        data = response.json()
        (hit,) = data["results"]
        meta = data["meta"]
        if (
            hit["category"] != entity.kind
            or hit["query"] != value
            or not isinstance(hit["found"], bool)
        ):
            raise ValueError("Unexpected SproutsData lookup result")
        matches = hit.get("matches", [])
        if not isinstance(matches, list) or not all(isinstance(row, dict) for row in matches):
            raise ValueError("Invalid SproutsData matches")
        metadata = {"found": str(hit["found"]).lower(), "by": by}
        for key in ("request_id", "as_of", "charged_usd", "credits_charged"):
            if meta.get(key) is not None:
                metadata[key] = str(meta[key])
        return ProviderOutput(
            claims=self._map_results(entity, tuple(matches)) if hit["found"] and matches else (),
            usage_units=1,
            metadata=metadata,
        )
