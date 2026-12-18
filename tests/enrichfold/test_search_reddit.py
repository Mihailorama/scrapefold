"""Trimmed PRAW TestSubreddit.test_search listing with TestSubmission.test_comments post.
https://github.com/praw-dev/praw/tree/22f647ded1f49d77d4a09f653a6cfe437b6368e3/tests/integration/cassettes
"""

import json
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from scrapefold.cli import app


@pytest.mark.parametrize(
    "flags",
    [
        ["--engine", "reddit", "--subreddit", "redditdev,Python"],
        ["--reddit", "r/redditdev,r/Python"],
    ],
)
def test_topic(flags: list[str], httpx_mock: HTTPXMock) -> None:
    listing, thread = json.loads((Path(__file__).parent / "fixtures/reddit.json").read_text())
    httpx_mock.add_response(json=listing)
    httpx_mock.add_response(json=thread)
    result = CliRunner().invoke(app, ["search", "PRAW", *flags, "--json"])
    assert result.exit_code == 0, result.output
    search, comments = httpx_mock.get_requests()
    assert search.url.path == "/r/redditdev+Python/search.json"
    assert search.url.params["restrict_sr"] == "on"
    assert search.url.params["q"] == "PRAW"
    assert comments.url.path == "/comments/2gmzqe.json"
    assert comments.url.params["sort"] == "top"
    (row,) = json.loads(result.stdout)["results"]
    assert set(row) == {"engine", "engines", "title", "url", "snippet", "score"}
    assert row["engine"] == "reddit"
    assert row["url"].startswith("https://www.reddit.com/r/redditdev/comments/2gmzqe/")
    assert "Top comment: Quick question" in row["snippet"]


def test_blocked(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(status_code=403)
    result = CliRunner().invoke(app, ["search", "PRAW", "--engine", "reddit", "--json"])
    assert result.exit_code == 1
    assert "HTTP 403" in json.loads(result.stdout)["error"]


def test_invalid_scope(httpx_mock: HTTPXMock) -> None:
    result = CliRunner().invoke(app, ["search", "PRAW", "--reddit", "../", "--json"])
    assert result.exit_code == 1
    assert "subreddit" in json.loads(result.stdout)["error"]
    assert not httpx_mock.get_requests()
