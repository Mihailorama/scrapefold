"""Opt-in Monid JSON catalog and research adapter (SCRAPEFOLD-77)."""

from __future__ import annotations

import asyncio
import math
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from .models import Claim, Entity
from .research import ProviderOutput


@dataclass(frozen=True)
class MonidResponse:
    data: Any
    run_id: str
    cost_usd: Decimal | None


def _usd(amount: Any, *, estimate: bool = False) -> Decimal:
    if isinstance(amount, dict) and amount.get("currency") == "USD":
        value = amount.get("value")
        unit = amount.get("unit", "USD")
        if type(value) in (int, float, Decimal):
            dollars = Decimal(str(value))
            if dollars.is_finite() and dollars >= 0:
                if unit == "USD":
                    return dollars
                if unit == "MICRO_DOLLAR" and not estimate:
                    return dollars / 1_000_000
    raise ValueError("Invalid or unbounded Monid USD amount")


class MonidClient:
    def __init__(self, api_key: str | None = None) -> None:
        key = (api_key or os.getenv("MONID_API_KEY", "")).strip()
        if not key:
            raise ValueError("Set MONID_API_KEY or pass api_key")
        self._headers = {"Authorization": f"Bearer {key}"}

    async def _catalog(self, path: str, **fields: Any) -> dict[str, Any]:
        async with httpx.AsyncClient(headers=self._headers, timeout=30) as client:
            response = await client.post(f"https://api.monid.ai/v1/{path}", json=fields)
        response.raise_for_status()
        data = response.json(parse_float=Decimal)
        if not isinstance(data, dict):
            raise ValueError("Invalid Monid catalog response")
        return data

    async def discover(self, query: str, *, limit: int = 5) -> dict[str, Any]:
        if not query.strip() or len(query) > 1000 or not 1 <= limit <= 40:
            raise ValueError("Invalid Monid query or limit")
        return await self._catalog("discover", query=query, limit=limit)

    async def inspect(self, provider: str, endpoint: str) -> dict[str, Any]:
        return await self._catalog("inspect", provider=provider, endpoint=endpoint)

    async def run(
        self,
        provider: str,
        endpoint: str,
        request: Mapping[str, Any],
        *,
        max_cost_usd: float = 1.0,
        timeout_s: float = 90,
    ) -> MonidResponse:
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be positive and finite")
        if not math.isfinite(max_cost_usd) or max_cost_usd < 0:
            raise ValueError("max_cost_usd must be finite and non-negative")
        run_id = "unknown"

        async def submit_once() -> MonidResponse:
            nonlocal run_id
            info = await self.inspect(provider, endpoint)
            price = info.get("price")
            if info.get("provider") != provider or info.get("endpoint") != endpoint:
                raise ValueError("Monid inspection did not match the requested endpoint")
            if (
                not isinstance(price, dict)
                or price.get("type") != "PER_CALL"
                or price.get("flatFee") is not None
            ):
                raise ValueError("Unbounded Monid price, expected PER_CALL")
            if _usd(price.get("amount"), estimate=True) > Decimal(str(max_cost_usd)):
                raise ValueError("Monid estimate exceeds max_cost_usd")
            async with httpx.AsyncClient(
                base_url="https://api.monid.ai/v1/", headers=self._headers, timeout=timeout_s
            ) as client:
                response = await client.post(
                    "run", json={"provider": provider, "endpoint": endpoint, "input": dict(request)}
                )
                while True:
                    try:
                        data = response.json()
                    except ValueError:
                        raise RuntimeError(
                            f"Monid HTTP {response.status_code}, invalid JSON (runId={run_id})"
                        ) from None
                    current = data.get("runId") if isinstance(data, dict) else None
                    if (
                        not isinstance(current, str)
                        or not re.fullmatch(r"[a-zA-Z0-9_-]+", current)
                        or (run_id != "unknown" and run_id != current)
                    ):
                        raise RuntimeError(
                            f"Monid HTTP {response.status_code}, invalid runId (runId={run_id})"
                        )
                    run_id = current
                    status = data.get("status")
                    if response.status_code == 408 or status == "TIMED_OUT":
                        raise TimeoutError
                    if response.is_error:
                        raise RuntimeError(f"Monid HTTP {response.status_code} (runId={run_id})")
                    if status in ("READY", "RUNNING", "STOPPING") or (
                        response.status_code == 202 and status is None
                    ):
                        await asyncio.sleep(1)
                        response = await client.get(f"runs/{run_id}")
                        continue
                    if status != "COMPLETED":
                        raise RuntimeError(f"Monid {status} (runId={run_id})")
                    break
            code = (data.get("providerResponse") or {}).get("httpStatus", 200)
            if code >= 400:
                raise RuntimeError(f"Monid provider HTTP {code} (runId={run_id})")
            actual = (data.get("billing") or {}).get("actualCost", data.get("cost"))
            return MonidResponse(
                data["output"], run_id, _usd(actual) if actual is not None else None
            )

        try:
            return await asyncio.wait_for(submit_once(), timeout_s)
        except (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException) as exc:  # noqa: UP041
            raise TimeoutError(f"Monid timeout (runId={run_id}). Do not resubmit.") from exc


class MonidProvider:
    def __init__(
        self,
        provider: str,
        endpoint: str,
        request: Mapping[str, Any] | Callable[[Entity], Mapping[str, Any]],
        map_response: Callable[[Entity, Any], Iterable[Claim]],
        *,
        api_key: str | None = None,
        max_cost_usd: float = 1.0,
        timeout_s: float = 90,
    ) -> None:
        self._client = MonidClient(api_key)
        self._provider = provider
        self._endpoint = endpoint
        self._request = request
        self._map_response = map_response
        self._max_cost = max_cost_usd
        self._timeout = timeout_s

    def research(self, entity: Entity) -> ProviderOutput:
        request = self._request(entity) if callable(self._request) else self._request
        result = asyncio.run(
            self._client.run(
                self._provider,
                self._endpoint,
                request,
                max_cost_usd=self._max_cost,
                timeout_s=self._timeout,
            )
        )
        metadata = {"provider": self._provider, "endpoint": self._endpoint, "run_id": result.run_id}
        if result.cost_usd is not None:
            metadata["cost_usd"] = str(result.cost_usd)
        return ProviderOutput(
            claims=self._map_response(entity, result.data), metadata=metadata, usage_units=1
        )
