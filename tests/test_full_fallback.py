"""Offline general ladder regression checks (SCRAPEFOLD-93)."""

import socket
import ssl

import httpx
import pytest

from scrapefold import AllEnginesFailed, Policy, ScrapeOptions, ScrapeResult, scrape
from scrapefold.engines import _REGISTRY, get_engine
from scrapefold.engines.base import ScrapeEngine
from scrapefold.ladders import flatten_ladder, get_ladder

URL = "https://example.com/news?q=1"
GENERAL = flatten_ladder(get_ladder("static_general"))
PAID = [name for name in GENERAL if get_engine(name).CAPABILITIES.estimated_cost_usd]


@pytest.fixture
def ladder(monkeypatch):
    calls = []
    replies = {}
    unavailable = set()

    class Stub(ScrapeEngine):
        def is_available(self):
            return self.NAME not in unavailable

        async def _fetch(self, url, opts):
            calls.append((self.NAME, url, opts.timeout_s))
            reply = replies.get(self.NAME, 403)
            if callable(reply):
                return reply(opts)
            if isinstance(reply, list):
                reply = reply.pop(0)
            if isinstance(reply, Exception):
                raise reply
            if isinstance(reply, tuple):
                reply, elapsed = reply
            else:
                elapsed = 1
            return ScrapeResult(
                url, "page", "page", None, self.NAME, elapsed, meta={"status_code": reply}
            )

    for name in GENERAL:
        caps = get_engine(name).CAPABILITIES
        cls = type(name, (Stub,), {"NAME": name, "CAPABILITIES": caps})
        monkeypatch.setitem(_REGISTRY, name, lambda cls=cls: cls)
    return calls, replies, unavailable


def test_free_before_paid():
    assert GENERAL[-len(PAID) :] == tuple(PAID)
    assert GENERAL[GENERAL.index("jina") + 1] == PAID[0]
    assert GENERAL.index("pydoll") < GENERAL.index("crawl4ai") < GENERAL.index("jina")
    assert "camoufox" in GENERAL


async def test_last_paid_reached(ladder):
    calls, replies, _ = ladder
    replies[PAID[-1]] = 200
    assert (await scrape(URL)).engine == PAID[-1]
    assert [name for name, *_ in calls] == list(GENERAL)


@pytest.mark.parametrize("extra", [{"policy": Policy(paid_allowed=False)}, {"max_cost_usd": 0}])
async def test_free_only(ladder, extra):
    calls, _, _ = ladder
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(extra=extra))
    assert [name for name, *_ in calls] == list(GENERAL[: -len(PAID)])


@pytest.mark.parametrize("available", [False, True])
async def test_half_budget_for_remote(ladder, available):
    calls, replies, unavailable = ladder
    if not available:
        unavailable.update(["jina", *PAID])
    replies.update(
        requests=(403, 12000),
        impersonate=(403, 12000),
        lightpanda=(403, 6000),
        obscura=200,
        jina=200,
    )
    result = await scrape(URL)
    assert result.engine == ("jina" if available else "obscura")
    assert calls[2][2] == (6 if available else 15)
    assert calls[-1][2] == (30 if available else 15)


async def test_missing_browser_does_not_consume_slot(ladder):
    _, replies, _ = ladder
    replies.update(
        camoufox=RuntimeError("BrowserType.launch: Executable doesn't exist at /example"), jina=200
    )
    result = await scrape(
        URL, ScrapeOptions(engines=("camoufox", "jina"), extra={"max_engines": 1})
    )
    assert result.engine == "jina"
    assert result.attempts[0].kind == "unavailable"


@pytest.mark.parametrize(
    "engine",
    [
        "impersonate",
        "scrapling_fast",
        "scrapling_stealth",
        "obscura",
        "camoufox",
        "cloakbrowser",
        "selenium",
        "crawl4ai",
        "pydoll",
        "apify_actor",
        "apify_linkedin",
        "outscraper",
        "firecrawl",
        "scrapingbee",
    ],
)
def test_sdk_missing(monkeypatch, engine):
    monkeypatch.setattr("scrapefold.engines.base.find_spec", lambda name: None)
    assert not get_engine(engine)(api_key="test").is_available()


@pytest.mark.parametrize(
    "start,other", [(URL, URL.replace("//", "//www.")), (URL.replace("//", "//www."), URL)]
)
async def test_dns_alternate(ladder, start, other):
    calls, replies, _ = ladder
    replies["requests"] = [socket.gaierror("unresolved"), 200]
    assert (await scrape(start)).url == other
    assert [url for _, url, _ in calls] == [start, other]


async def test_dns_both_fail(ladder):
    calls, replies, _ = ladder
    replies["requests"] = httpx.ConnectError("[Errno -2] Name or service not known")
    with pytest.raises(AllEnginesFailed):
        await scrape(URL)
    assert [name for name, *_ in calls] == ["requests", "requests"]


@pytest.mark.parametrize("status", [404, 410])
@pytest.mark.parametrize("winner", ["impersonate", "lightpanda", "jina", "firecrawl", None])
async def test_disguised_not_found(ladder, status, winner):
    calls, replies, _ = ladder
    path = ["requests", "impersonate", "lightpanda", "jina", "firecrawl"]
    replies.update(dict.fromkeys(GENERAL, status))
    if winner:
        replies[winner] = 200
        assert (await scrape(URL)).engine == winner
        path = path[: path.index(winner) + 1]
    else:
        with pytest.raises(AllEnginesFailed):
            await scrape(URL)
    assert [name for name, *_ in calls] == path


@pytest.mark.parametrize(
    "second", [ConnectionResetError(), ssl.SSLError(), httpx.ConnectTimeout("connect")]
)
async def test_same_ip_skips_to_jina_then_paid(ladder, second):
    calls, replies, _ = ladder
    replies.update(requests=httpx.ConnectError("refused"), impersonate=second, firecrawl=200)
    result = await scrape(URL)
    assert [name for name, *_ in calls] == ["requests", "impersonate", "jina", "firecrawl"]
    assert result.attempts[2].kind == "same_ip_failure"


@pytest.mark.parametrize(
    "proxy,second",
    [(None, 403), (None, ImportError()), ("http://proxy.example", ConnectionResetError())],
)
async def test_keep_local_readers(ladder, proxy, second):
    _, replies, _ = ladder
    replies.update(requests=httpx.ConnectError("refused"), impersonate=second, lightpanda=200)
    assert (await scrape(URL, ScrapeOptions(proxy=proxy))).engine == "lightpanda"


async def test_library_env_once(tmp_path, monkeypatch, installed_sdk):
    from scrapefold import envfile

    path = tmp_path / "env"
    path.write_text("FIRECRAWL_API_KEY=from-file\nSF_TEST=unused\n")
    path.chmod(0o600)
    monkeypatch.setenv("SCRAPEFOLD_ENV_FILE", str(path))
    monkeypatch.setenv("SF_TEST", "real")
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    seen = []

    async def fetch(self, url, opts):
        seen.append(self.api_key)
        return ScrapeResult(url, "page", "page", None, self.NAME, 1)

    monkeypatch.setattr(get_engine("firecrawl"), "_fetch", fetch)
    opts = ScrapeOptions(engines=("firecrawl",))
    await scrape(URL, opts)
    assert envfile.os.environ["SF_TEST"] == "real"
    envfile.os.environ.pop("FIRECRAWL_API_KEY")
    with pytest.raises(AllEnginesFailed, match="unavailable"):
        await scrape(URL, opts)
    assert seen == ["from-file"]


async def test_reclassification_keeps_all_free_steps_before_paid(ladder):
    calls, replies, _ = ladder
    replies["requests"] = lambda opts: ScrapeResult(
        URL,
        "",
        "",
        "<html></html>",
        "requests",
        1,
        meta={"status_code": 403, "cookies": {"datadome": "x"}, "headers": {"x-datadome": "1"}},
    )
    replies["firecrawl"] = 200
    result = await scrape(URL)
    assert "reclassified:static_general->datadome_protected" in result.failures
    assert {name for name, *_ in calls[:-1]} == set(GENERAL[: -len(PAID)])
    assert calls[-2][0] == "jina"


async def test_automatic_free_steps_ignore_paid_keys(ladder, monkeypatch):
    _, replies, _ = ladder
    monkeypatch.setenv("JINA_API_KEY", "configured")
    monkeypatch.setenv("TWOCAPTCHA_API_KEY", "configured")
    seen = {}

    def record(name, status, opts):
        seen[name] = opts.extra
        return ScrapeResult(URL, "page", "page", None, name, 1, meta={"status_code": status})

    replies["cloakbrowser"] = lambda opts: record("cloakbrowser", 403, opts)
    replies["jina"] = lambda opts: record("jina", 200, opts)
    assert (await scrape(URL)).engine == "jina"
    assert seen["cloakbrowser"]["2captcha_api_key"] is None
    assert seen["jina"]["jina_keyless"]


async def test_stealth_browsers_get_independent_deadlines(ladder):
    calls, replies, _ = ladder
    replies.update(scrapling_stealth=(403, 16000), jina=200)
    assert (await scrape(URL, ScrapeOptions(timeout_s=120))).engine == "jina"
    assert [(name, timeout) for name, _, timeout in calls[4:8]] == [
        ("scrapling_stealth", 25),
        ("camoufox", 25),
        ("pydoll", 25),
        ("cloakbrowser", 25),
    ]


@pytest.mark.parametrize("kind", ["message", "nested", "curl"])
async def test_certificate_failure_keeps_local_browsers(ladder, kind):
    _, replies, _ = ladder
    failure = httpx.ConnectError("failed to connect")
    if kind == "message":
        failure = httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]")
    elif kind == "nested":
        failure.__cause__ = RuntimeError("wrapped")
        failure.__cause__.__cause__ = ssl.SSLError("CERTIFICATE_VERIFY_FAILED")
    else:
        failure.code = 60
    replies.update(requests=ConnectionRefusedError(), impersonate=failure, lightpanda=200)
    assert (await scrape(URL)).engine == "lightpanda"
