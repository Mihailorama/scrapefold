"""SCRAPEFOLD-80. Trimmed Create and Markdown-mode examples recorded from
https://docs.firecrawl.dev/features/monitoring.md with synthetic diff text.
List envelopes and delete follow https://docs.firecrawl.dev/api-reference/v2-openapi.json.
"""

import json
from pathlib import Path

import httpx
import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from scrapefold.cli import app

API = "https://api.firecrawl.dev/v2/monitor"
RESPONSES = json.loads((Path(__file__).parent / "fixtures/firecrawl_monitor.json").read_text())
MONITOR = RESPONSES["create"]["data"]
CHECK = RESPONSES["check"]["data"]
MID = MONITOR["id"]
CID = CHECK["id"]


@pytest.fixture(autouse=True)
def config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    file = tmp_path / "env"
    file.write_text("FIRECRAWL_API_KEY=file-key\n")
    file.chmod(0o600)
    monkeypatch.setenv("SCRAPEFOLD_ENV_FILE", str(file))
    monkeypatch.setenv("ENRICHFOLD_ENV_FILE", str(tmp_path / "absent"))
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-key")


def invoke(*args: str, stdin: str = "", error: bool = False):
    result = CliRunner().invoke(app, ["monitor", *args, "--json"], input=stdin)
    assert result.exit_code == (1 if error else 0), result.output
    assert "test-key" not in result.output
    out = json.loads(result.stdout)
    if error:
        assert set(out) == {"error"} and out["error"] in result.stderr
    return out


@pytest.mark.parametrize("source", ["stdin", "file", "flags"])
def test_create(source, tmp_path, httpx_mock: HTTPXMock):
    urls = ["https://example.org/a", "https://example.org/b"]
    body = {
        "name": "Example",
        "schedule": {"text": "daily"},
        "goal": "Track changes",
        "targets": [{"type": "scrape", "urls": [u]} for u in urls],
        "retentionDays": 90,
    }
    args = []
    if source == "flags":
        args = [
            "--name",
            "Example",
            "--schedule",
            "daily",
            "--goal",
            "Track changes",
            "--url",
            urls[0],
            "--url",
            urls[1],
            "--retention-days",
            "90",
        ]
    else:
        body["schedule"]["timezone"] = "UTC"
        if source == "file":
            path = tmp_path / "monitor.json"
            path.write_text(json.dumps(body))
            args = ["--file", str(path)]
    httpx_mock.add_response(
        method="POST",
        url=API,
        match_json=body,
        match_headers={"Authorization": "Bearer test-key"},
        json=RESPONSES["create"],
    )
    assert invoke("create", *args, stdin=json.dumps(body) if source == "stdin" else "") == {
        **RESPONSES["create"],
        "engine": "firecrawl",
    }


@pytest.mark.parametrize(
    ("args", "path", "response"),
    [
        (["list"], "", {"success": True, "data": [MONITOR]}),
        (
            ["checks", MID, "--limit", "5", "--status", "completed"],
            f"/{MID}/checks?limit=5&status=completed",
            {
                "success": True,
                "data": [{k: v for k, v in CHECK.items() if k not in ("pages", "next")}],
            },
        ),
        (["check", MID, CID, "--limit", "50"], f"/{MID}/checks/{CID}?limit=50", RESPONSES["check"]),
        (
            ["check", MID, CID, "--status", "changed"],
            f"/{MID}/checks/{CID}?status=changed",
            RESPONSES["check"],
        ),
        (["delete", MID], f"/{MID}", {"success": True}),
    ],
)
def test_from_file(args, path, response, monkeypatch, httpx_mock: HTTPXMock):
    monkeypatch.delenv("FIRECRAWL_API_KEY")
    httpx_mock.add_response(
        method="DELETE" if args[0] == "delete" else "GET",
        url=API + path,
        match_headers={"Authorization": "Bearer file-key"},
        json=response,
    )
    assert invoke(*args) == {**response, "engine": "firecrawl"}


@pytest.mark.parametrize(
    "args",
    [
        ["create"],
        ["create", "--name", "test"],
        ["delete", "../bad"],
        ["check", MID],
        ["checks", MID, "--limit", "0"],
    ],
)
def test_invalid(args, httpx_mock):
    invoke(*args, stdin="bad json", error=True)
    assert not httpx_mock.get_requests()


def test_no_key(tmp_path, monkeypatch, httpx_mock):
    monkeypatch.delenv("FIRECRAWL_API_KEY")
    (tmp_path / "env").chmod(0o644)
    assert "FIRECRAWL_API_KEY" in invoke("list", error=True)["error"]
    assert not httpx_mock.get_requests()


@pytest.mark.parametrize("code", [200, 401, 429])
def test_failure(code, httpx_mock):
    httpx_mock.add_response(status_code=code, json={"success": False, "error": "denied test-key"})
    assert "denied" in invoke("list", error=True)["error"]


def test_timeout(httpx_mock):
    httpx_mock.add_exception(httpx.ReadTimeout("test-key"))
    assert "ReadTimeout" in invoke("list", error=True)["error"]


def test_bad_gateway(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(status_code=502, text="<html>test-key</html>")
    assert "502" in invoke("list", error=True)["error"]
