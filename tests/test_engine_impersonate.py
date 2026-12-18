"""ImpersonateEngine: Safari fingerprint first, link-preview UAs only when blocked (SCRAPEFOLD-17)."""

from __future__ import annotations

from typing import Any

import pytest

from scrapefold.engines import impersonate as mod
from scrapefold.engines.base import RedirectScopeViolation
from scrapefold.options import ScrapeOptions

_PAGE = "<html><body><h1>Shoes</h1><p>" + "Real product listing text. " * 20 + "</p></body></html>"
_BLOCK = "<html><body><h1>Access Denied</h1><p>Just a moment...</p></body></html>"


class _Resp:
    def __init__(self, url: str, status: int, body: str, location: str | None = None) -> None:
        self.url, self.status_code, self.text = url, status, body
        self.headers = {"content-type": "text/html"} | ({"location": location} if location else {})
        self.cookies: dict[str, str] = {}


def _fake_session(answers: dict[str | None, _Resp], seen: list[Any]) -> type:
    """Answer by User-Agent (None = Safari default); a list of responses answers in order."""

    class Session:
        def __init__(self, **kwargs: Any) -> None:
            assert kwargs["impersonate"] == "safari"

        async def __aenter__(self) -> Session:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        async def get(self, url: str, headers: dict[str, str], allow_redirects: bool) -> _Resp:
            ua = headers.get("User-Agent")
            seen.append((url, ua))
            answer = answers[ua]
            return answer.pop(0) if isinstance(answer, list) else answer

    return Session


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    calls: list[Any] = []
    monkeypatch.setattr(mod, "_session_class", lambda: _fake_session(_answers, calls))
    return calls


_answers: dict[Any, Any] = {}


@pytest.mark.anyio
async def test_safari_success_makes_one_request(seen: list[Any]) -> None:
    _answers.clear()
    _answers[None] = _Resp("https://shop.test/", 200, _PAGE)
    res = await mod.ImpersonateEngine().scrape("https://shop.test/")
    assert "Shoes" in res.markdown and res.meta["impersonate_attempt"] == "safari"
    assert len(seen) == 1


@pytest.mark.anyio
async def test_blocked_falls_back_to_link_preview(seen: list[Any]) -> None:
    _answers.clear()
    slack, preview = (ua for _, ua in mod._ATTEMPTS[1:])
    _answers.update(
        {
            None: _Resp("https://shop.test/", 403, _BLOCK),
            slack: _Resp("https://shop.test/", 403, _BLOCK),
            preview: _Resp("https://shop.test/", 200, _PAGE),
        }
    )
    res = await mod.ImpersonateEngine().scrape("https://shop.test/")
    assert res.meta["impersonate_attempt"] == "link_preview" and "Shoes" in res.text
    assert [ua for _, ua in seen] == [None, slack, preview]


@pytest.mark.anyio
async def test_fallbacks_off_returns_block_after_one_try(seen: list[Any]) -> None:
    _answers.clear()
    _answers[None] = _Resp("https://shop.test/", 403, _BLOCK)
    opts = ScrapeOptions(extra={"impersonate_fallbacks": False})
    res = await mod.ImpersonateEngine().scrape("https://shop.test/", opts)
    assert res.meta["status_code"] == 403 and len(seen) == 1


@pytest.mark.anyio
async def test_off_host_redirect_rejected_under_scope(seen: list[Any]) -> None:
    _answers.clear()
    _answers[None] = _Resp("https://shop.test/", 302, "", location="http://169.254.169.254/")
    opts = ScrapeOptions(extra={"same_host_redirect_scope": {"root": "https://shop.test/"}})
    with pytest.raises(RedirectScopeViolation):
        await mod.ImpersonateEngine().scrape("https://shop.test/", opts)
