"""Trimmed PRAW TestSubreddit.test_search listing with TestSubmission.test_comments post.
https://github.com/praw-dev/praw/tree/22f647ded1f49d77d4a09f653a6cfe437b6368e3/tests/integration/cassettes
"""

import json
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from enrichfold.search import SearchOptions, search
from scrapefold.cli import app


@pytest.fixture(autouse=True)
def credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONID_API_KEY", " ")
    monkeypatch.setenv("REDDIT_CLIENT_ID", "test")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "secret")


@pytest.mark.parametrize(
    "flags",
    [
        ["--engine", "reddit", "--subreddit", "redditdev,Python"],
        ["--reddit", "r/redditdev,r/Python"],
    ],
)
def test_topic(flags: list[str], httpx_mock: HTTPXMock) -> None:
    listing, thread = json.loads((Path(__file__).parent / "fixtures/reddit.json").read_text())
    httpx_mock.add_response(json={"access_token": "fake"})
    httpx_mock.add_response(json=listing)
    httpx_mock.add_response(json=thread)
    result = CliRunner().invoke(app, ["search", "PRAW", *flags, "--json"])
    assert result.exit_code == 0, result.output
    token, search, comments = httpx_mock.get_requests()
    assert str(token.url) == "https://www.reddit.com/api/v1/access_token"
    assert token.headers["authorization"].startswith("Basic ")
    assert token.content == b"grant_type=client_credentials"
    assert search.url.host == comments.url.host == "oauth.reddit.com"
    assert search.headers["authorization"] == comments.headers["authorization"] == "Bearer fake"
    assert search.url.path == "/r/redditdev+Python/search"
    assert search.url.params["restrict_sr"] == "on"
    assert search.url.params["q"] == "PRAW"
    assert comments.url.path == "/comments/2gmzqe"
    assert comments.url.params["sort"] == "top"
    (row,) = json.loads(result.stdout)["results"]
    assert set(row) == {"engine", "engines", "title", "url", "snippet", "score"}
    assert row["engine"] == "reddit"
    assert row["url"].startswith("https://www.reddit.com/r/redditdev/comments/2gmzqe/")
    assert "Top comment: Quick question" in row["snippet"]


async def test_post_date_is_utc(httpx_mock: HTTPXMock) -> None:
    post = {
        "id": "abc",
        "title": "Launch",
        "permalink": "/r/example/comments/abc/launch/",
        "created_utc": 1798242900.0,
    }
    httpx_mock.add_response(json={"access_token": "fake"})
    httpx_mock.add_response(json={"data": {"children": [{"kind": "t3", "data": post}]}})
    httpx_mock.add_response(status_code=404)
    (result,) = await search("launch", SearchOptions(engines=("reddit",)))
    assert result.published_at == "2026-12-25"


def test_blocked(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(status_code=403)
    result = CliRunner().invoke(app, ["search", "PRAW", "--engine", "reddit", "--json"])
    assert result.exit_code == 1
    assert "REDDIT_CLIENT_SECRET" in json.loads(result.stdout)["error"]


def test_invalid_scope(httpx_mock: HTTPXMock) -> None:
    result = CliRunner().invoke(app, ["search", "PRAW", "--reddit", "../", "--json"])
    assert result.exit_code == 1
    assert "subreddit" in json.loads(result.stdout)["error"]
    assert not httpx_mock.get_requests()


def test_missing_credentials(monkeypatch: pytest.MonkeyPatch, httpx_mock: HTTPXMock) -> None:
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", " ")
    result = CliRunner().invoke(app, ["search", "asyncio", "--reddit", "Python", "--json"])
    assert result.exit_code == 1
    error = json.loads(result.stdout)["error"]
    assert all(
        name in error for name in ("MONID_API_KEY", "REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET")
    )
    assert not httpx_mock.get_requests()
