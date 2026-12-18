"""SCRAPEFOLD-65: `scrapefold actor` over the Apify REST API."""

from __future__ import annotations

import json

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from scrapefold.cli import app

API = "https://api.apify.com/v2"


@pytest.fixture(autouse=True)
def _token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APIFY_API_TOKEN", raising=False)
    monkeypatch.setenv("APIFY_TOKEN", "tok")


def _run(*args: str) -> dict | list:
    result = CliRunner().invoke(app, ["actor", *args, "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def test_search(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{API}/store?search=tiktok&limit=10",
        json={
            "data": {
                "items": [
                    {
                        "username": "clockworks",
                        "name": "tiktok-scraper",
                        "title": "TikTok",
                        "currentPricingInfo": {"pricingModel": "PAY_PER_EVENT"},
                    }
                ]
            }
        },
    )
    out = _run("search", "tiktok")
    assert out[0]["id"] == "clockworks/tiktok-scraper"
    assert httpx_mock.get_requests()[0].headers["Authorization"] == "Bearer tok"


def test_info_reads_input_schema(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        url=f"{API}/acts/apify~x", json={"data": {"username": "apify", "name": "x"}}
    )
    httpx_mock.add_response(
        url=f"{API}/acts/apify~x/builds/default",
        json={"data": {"inputSchema": json.dumps({"properties": {"q": {"type": "string"}}})}},
    )
    assert _run("info", "apify/x")["input_schema"]["properties"]["q"]["type"] == "string"


def test_run_polls_until_finished(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(
        method="POST",
        url=f"{API}/acts/apify~x/runs?waitForFinish=60",
        json={"data": {"id": "r1", "status": "RUNNING"}},
    )
    httpx_mock.add_response(
        url=f"{API}/actor-runs/r1?waitForFinish=60",
        json={"data": {"id": "r1", "status": "SUCCEEDED", "defaultDatasetId": "d1"}},
        is_optional=True,
    )
    out = _run("run", "apify/x", "--input", '{"q": "a"}', "--wait", "120")
    assert json.loads(httpx_mock.get_requests()[0].content) == {"q": "a"}
    assert out["status"] == "SUCCEEDED"
    assert out["dataset_id"] == "d1"


def test_items_falls_back_to_run_dataset(httpx_mock: HTTPXMock) -> None:
    q = "limit=5&clean=true&format=json"
    httpx_mock.add_response(url=f"{API}/datasets/r1/items?{q}", status_code=404, json={})
    httpx_mock.add_response(url=f"{API}/actor-runs/r1/dataset/items?{q}", json=[{"a": 1}])
    assert _run("items", "r1", "--limit", "5") == [{"a": 1}]


def test_missing_token_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APIFY_TOKEN")
    result = CliRunner().invoke(app, ["actor", "search", "x"])
    assert result.exit_code == 1
    assert "APIFY_TOKEN" in result.output
