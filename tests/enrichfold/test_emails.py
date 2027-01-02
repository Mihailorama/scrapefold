"""Trimmed API examples with synthetic identities. Sources in docs/enrichfold/emails.md."""

import json
from unittest.mock import AsyncMock

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from enrichfold import cli, emails, leadocean
from enrichfold.emails import EmailAttempt
from scrapefold import find_email, verify_email
from scrapefold.cli import app

HUNTER = "https://api.hunter.io/v2"
SNOV = "https://api.snov.io"
ZERO = "https://api.zerobounce.net/v2"
OCEAN = "https://api.leadocean.io/v1"
PERSON = {"first_name": "Jane", "last_name": "Doe", "domain": "company.test"}
EMAIL = "jane.doe@company.test"
PAGE = "https://company.test/about"


@pytest.fixture(autouse=True)
def offline(monkeypatch, httpx_mock: HTTPXMock):
    for name in (
        "HUNTER_API_KEY",
        "SNOV_CLIENT_ID",
        "SNOV_CLIENT_SECRET",
        "ZEROBOUNCE_API_KEY",
        "LEADOCEAN_API_KEY",
    ):
        monkeypatch.setenv(name, "")
    monkeypatch.setattr(leadocean, "_pace", AsyncMock())


def hunter(mock, *, plan="Free", pool="credits", used=0, remaining=50):
    mock.add_response(
        url=f"{HUNTER}/account",
        match_headers={"X-API-KEY": "test"},
        json={
            "data": {
                "plan_name": plan,
                "requests": {
                    pool: {"used": used, "available": used + remaining, "remaining": remaining}
                },
            }
        },
    )


def snov(mock, monkeypatch, balance="25000.00"):
    monkeypatch.setenv("SNOV_CLIENT_ID", "id")
    monkeypatch.setenv("SNOV_CLIENT_SECRET", "test")
    mock.add_response(
        method="POST",
        url=f"{SNOV}/v1/oauth/access_token",
        match_content=b"grant_type=client_credentials&client_id=id&client_secret=test",
        json={"access_token": "token", "token_type": "Bearer", "expires_in": 3600},
    )
    mock.add_response(
        url=f"{SNOV}/v1/get-balance",
        match_headers={"Authorization": "Bearer token"},
        json={"success": True, "data": {"balance": balance, "teamwork": False}},
    )


def ocean(mock, remaining):
    mock.add_response(
        url=f"{OCEAN}/account",
        match_headers={"x-api-key": "test"},
        json={
            "success": True,
            "data": {
                "account": {"plan": "free"},
                "records": {"remaining": remaining, "whenOver": "refused", "addOn": 0},
            },
        },
    )


async def test_site_first_stops_before_accounts(httpx_mock, monkeypatch):
    monkeypatch.setenv("HUNTER_API_KEY", "test")
    httpx_mock.add_response(url="https://company.test", text='<a href="/about">Team</a>')
    httpx_mock.add_response(url=PAGE, text=f"info@company.test Jane Doe {EMAIL}")
    result = await find_email(**PERSON, allow_paid=True)
    assert (result.value, result.provider, result.source_url) == (EMAIL, "site", PAGE)
    assert result.status == "unknown" and result.confidence is None
    assert result.attempts == (EmailAttempt("site", "hit"),)


async def test_no_keys_no_guesses(httpx_mock):
    httpx_mock.add_response(
        url="https://company.test",
        text="Jane Doe info@company.test janet.doe@company.test jane.doe@other.test",
    )
    result = await find_email(**PERSON)
    assert result.value is None
    assert result.attempts == (
        EmailAttempt("site", "miss"),
        EmailAttempt("hunter", "unavailable"),
        EmailAttempt("snov", "unavailable"),
        EmailAttempt("leadocean", "unavailable"),
    )
    check = await verify_email(EMAIL)
    assert len(check.attempts) == 4 and all(a.outcome == "unavailable" for a in check.attempts)
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.parametrize("provenance", ["found", "inferred"])
async def test_hunter_finder(httpx_mock, monkeypatch, provenance):
    monkeypatch.setenv("HUNTER_API_KEY", "test")
    hunter(httpx_mock, pool="searches")
    httpx_mock.add_response(
        url=f"{HUNTER}/email-finder/found",
        match_params=PERSON,
        json={
            "data": {
                "email": EMAIL,
                "score": 97,
                "sources": [{"uri": PAGE}],
                "verification": {"status": "valid"},
                "provenance": provenance,
            }
        },
        headers={"X-Credits-Used": "1"},
    )
    result = await find_email(**PERSON, providers=["hunter"])
    if provenance == "found":
        assert (result.value, result.confidence, result.status) == (EMAIL, 97, "valid")
        assert result.source_url == PAGE
        assert result.attempts == (EmailAttempt("hunter", "hit", "free", 1),)
    else:
        assert result.value is None


@pytest.mark.parametrize("settled", [True, False])
async def test_free_before_paid_and_unknown_asks_the_next(httpx_mock, monkeypatch, settled):
    monkeypatch.setenv("HUNTER_API_KEY", "test")
    monkeypatch.setenv("ZEROBOUNCE_API_KEY", "test")
    hunter(httpx_mock, used=49.5, remaining=0.5)
    httpx_mock.add_response(url=f"{ZERO}/getcredits", json={"Credits": "100"})
    httpx_mock.add_response(
        url=f"{HUNTER}/email-verifier",
        match_params={"email": EMAIL},
        json={"data": {"email": EMAIL, "status": "unknown", "score": 0}},
        headers={"X-Credits-Used": "0.5"},
    )
    if settled:
        httpx_mock.add_response(
            url=f"{ZERO}/validate", json={"address": EMAIL, "status": "invalid"}
        )
    else:
        httpx_mock.add_response(url=f"{ZERO}/validate", status_code=503)
    result = await verify_email(EMAIL, ["zerobounce", "hunter"], allow_paid=True)
    assert [a.provider for a in result.attempts] == ["hunter", "zerobounce"]
    assert result.attempts[0] == EmailAttempt("hunter", "hit", "free", 0.5)
    expected = ("zerobounce", "invalid") if settled else ("hunter", "unknown")
    assert (result.provider, result.status) == expected


async def test_exhausted_and_unknown_quota(httpx_mock, monkeypatch):
    monkeypatch.setenv("HUNTER_API_KEY", "test")
    hunter(httpx_mock, used=50, remaining=0)
    snov(httpx_mock, monkeypatch)
    monkeypatch.setenv("ZEROBOUNCE_API_KEY", "test")
    httpx_mock.add_response(url=f"{ZERO}/getcredits", json={"Credits": "100"})
    result = await verify_email(EMAIL)
    assert result.attempts == (
        EmailAttempt("hunter", "quota_exhausted"),
        EmailAttempt("snov", "quota_unknown"),
        EmailAttempt("zerobounce", "quota_unknown"),
        EmailAttempt("leadocean", "unavailable"),
    )


async def test_credit_pack_and_missing_quota_are_not_free(httpx_mock, monkeypatch):
    monkeypatch.setenv("HUNTER_API_KEY", "test")
    hunter(httpx_mock, used=50, remaining=100)
    assert (await verify_email(EMAIL)).attempts[0].outcome == "paid_only"
    httpx_mock.add_response(url=f"{HUNTER}/account", json={"data": {"plan_name": "Free"}})
    assert (await verify_email(EMAIL)).attempts[0].outcome == "quota_unknown"


async def test_error_falls_through_to_paid_verifier(httpx_mock, monkeypatch):
    monkeypatch.setenv("HUNTER_API_KEY", "test")
    monkeypatch.setenv("ZEROBOUNCE_API_KEY", "test")
    hunter(httpx_mock, pool="verifications")
    httpx_mock.add_response(
        url=f"{HUNTER}/email-verifier", match_params={"email": EMAIL}, status_code=503
    )
    httpx_mock.add_response(
        method="POST",
        url=f"{ZERO}/getcredits",
        match_content=b"api_key=test",
        json={"Credits": "2"},
    )
    httpx_mock.add_response(
        method="POST",
        url=f"{ZERO}/validate",
        match_content=b"api_key=test&email=jane.doe%40company.test",
        json={
            "address": EMAIL,
            "status": "valid",
            "sub_status": "accept_all",
            "catchall_domain": True,
        },
    )
    result = await verify_email(EMAIL, ["hunter", "zerobounce"], allow_paid=True)
    assert result.value == EMAIL and result.status == "catch_all" and result.confidence is None
    assert result.attempts == (
        EmailAttempt("hunter", "error", "free", None),
        EmailAttempt("zerobounce", "hit", "paid", 1),
    )


@pytest.mark.parametrize("verify", [False, True])
async def test_snov_task(httpx_mock, monkeypatch, verify):
    snov(httpx_mock, monkeypatch)
    monkeypatch.setattr(emails.asyncio, "sleep", AsyncMock())
    path = "email-verification" if verify else "emails-by-domain-by-name"
    url = f"{SNOV}/v2/{path}"
    start = {"match_params": {"emails[]": EMAIL}} if verify else {"match_json": {"rows": [PERSON]}}
    httpx_mock.add_response(
        method="POST", url=f"{url}/start", **start, json={"data": {"task_hash": "task"}}
    )
    httpx_mock.add_response(url=f"{url}/result?task_hash=task", json={"status": "in_progress"})
    row = (
        {"email": EMAIL, "result": {"smtp_status": "unknown", "unknown_status_reason": "catchall"}}
        if verify
        else {"people": "Jane Doe", "result": [{"email": EMAIL, "smtp_status": "valid"}]}
    )
    httpx_mock.add_response(
        url=f"{url}/result?task_hash=task", json={"status": "completed", "data": [row]}
    )
    if verify:
        result = await verify_email(EMAIL, ["snov"], True)
        assert result.status == "catch_all" and result.attempts[-1].credits == 0
    else:
        result = await find_email(**PERSON, providers=["snov"], allow_paid=True)
        assert result.status == "valid" and result.attempts[-1].credits == 1
    assert result.value == EMAIL and result.provider == "snov"


async def test_leadocean_needs_two_records_to_find(httpx_mock, monkeypatch):
    monkeypatch.setenv("LEADOCEAN_API_KEY", "test")
    ocean(httpx_mock, 1)
    skipped = await find_email(**PERSON, providers=["leadocean"])
    assert skipped.attempts[0].outcome == "quota_exhausted"
    ocean(httpx_mock, 2)
    url = "https://www.linkedin.com/in/jane-doe"
    row = {"profile_data": {"profile_full_name": "Jane Doe", "profile_url": url}}
    httpx_mock.add_response(
        url=f"{OCEAN}/people/search",
        match_json={"q": "Jane Doe", "domain": ["company.test"], "limit": 1},
        json={"success": True, "data": [row], "meta": {"credits": 1}},
    )
    work = {"type": "work", "email": EMAIL, "status": "catch_all_valid"}
    httpx_mock.add_response(
        url=f"{OCEAN}/people/enrich",
        match_json={"linkedin_url": url, "reveal_email": True},
        json={
            "success": True,
            "data": {"contact_data": {"contact_emails": [work]}},
            "meta": {"credits": 1},
        },
    )
    result = await find_email(**PERSON, providers=["leadocean"])
    assert result.value == EMAIL and result.source_url == url and result.status == "catch_all"
    assert result.attempts == (EmailAttempt("leadocean", "hit", "free", 2),)


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("verify", [False, True])
def test_email_cli(legacy, verify, capsys, httpx_mock, monkeypatch):
    if verify:
        args = ["verify", EMAIL, "--allow-paid"]
        monkeypatch.setenv("HUNTER_API_KEY", "test")
        hunter(httpx_mock, plan="Growth")
        httpx_mock.add_response(
            url=f"{HUNTER}/email-verifier",
            match_params={"email": EMAIL},
            json={"data": {"email": EMAIL, "status": "valid", "accept_all": True}},
        )
    else:
        args = ["find", "--first", "Jane", "--last", "Doe", "--domain", "company.test"]
        httpx_mock.add_response(url="https://company.test", text=EMAIL)
    argv = ["email", *args, "--json"]
    if legacy:
        with pytest.raises(SystemExit) as exc:
            cli.main(argv)
        assert exc.value.code == 0
        out = capsys.readouterr().out
    else:
        run = CliRunner().invoke(app, argv)
        assert run.exit_code == 0, run.output
        out = run.stdout
    data = json.loads(out)
    assert data["value"] == EMAIL and data["status"] == ("catch_all" if verify else "unknown")
    assert data["attempts"][-1]["outcome"] == "hit"
    assert data["attempts"][-1]["cost"] == ("paid" if verify else "free")


@pytest.mark.parametrize("returned", [EMAIL, "other@company.test"])
async def test_leadocean_verifies_only_the_requested_mailbox(httpx_mock, monkeypatch, returned):
    monkeypatch.setenv("LEADOCEAN_API_KEY", "test")
    ocean(httpx_mock, 1)
    work = {"type": "work", "email": returned, "status": "verified"}
    httpx_mock.add_response(
        url=f"{OCEAN}/people/enrich",
        match_json={"email": EMAIL, "reveal_email": True},
        json={
            "success": True,
            "data": {"contact_data": {"contact_emails": [work]}},
            "meta": {"credits": 1},
        },
    )
    result = await verify_email(EMAIL, ["leadocean"])
    assert result.status == ("valid" if returned == EMAIL else "unknown")
    assert result.value == (EMAIL if returned == EMAIL else None)


def test_cli_provider_failure_keeps_attempts(httpx_mock, monkeypatch):
    monkeypatch.setenv("ZEROBOUNCE_API_KEY", "test")
    httpx_mock.add_response(url=f"{ZERO}/getcredits", json={"Credits": "-1"})
    run = CliRunner().invoke(app, ["email", "verify", EMAIL, "--json", "--allow-paid"])
    assert run.exit_code == 1
    data = json.loads(run.stdout)
    assert "zerobounce" in data["error"]
    assert data["attempts"][2]["outcome"] == "error"
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.parametrize(
    "account,records,outcome",
    [
        ("free", {"remaining": 5}, "quota_unknown"),
        ("free", {"remaining": 5, "addOn": 5}, "paid_only"),
        ("growth", {"remaining": 0, "addOn": 0}, "quota_exhausted"),
    ],
)
async def test_leadocean_quota_is_not_guessed(httpx_mock, monkeypatch, account, records, outcome):
    monkeypatch.setenv("LEADOCEAN_API_KEY", "test")
    httpx_mock.add_response(
        url=f"{OCEAN}/account",
        json={"success": True, "data": {"account": {"plan": account}, "records": records}},
    )
    assert (await verify_email(EMAIL, ["leadocean"])).attempts[0].outcome == outcome


async def test_leadocean_finds_a_second_work_address(httpx_mock, monkeypatch):
    monkeypatch.setenv("LEADOCEAN_API_KEY", "test")
    ocean(httpx_mock, 1)
    rows = [
        {"type": "work", "email": "jane@other.test", "status": "invalid"},
        {"type": "work", "email": EMAIL, "status": "verified"},
    ]
    httpx_mock.add_response(
        url=f"{OCEAN}/people/enrich",
        json={
            "success": True,
            "data": {"contact_data": {"contact_emails": rows}},
            "meta": {"credits": 1},
        },
    )
    assert (await verify_email(EMAIL, ["leadocean"])).status == "valid"


async def test_unreachable_site_is_an_error(httpx_mock):
    httpx_mock.add_response(url="https://company.test", status_code=503)
    assert (await find_email(**PERSON, providers=["site"])).attempts[0].outcome == "error"
