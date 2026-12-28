"""Offline general ladder regression checks (SCRAPEFOLD-93)."""

import socket
import ssl

import httpx
import pytest

from scrapefold import AllEnginesFailed, Policy, ScrapeOptions, ScrapeResult, scrape
from scrapefold.engines import _REGISTRY, get_engine
from scrapefold.engines.base import ScrapeEngine
from scrapefold.ladders import OPT_IN_BROWSERS, flatten_ladder, get_ladder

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

    for name in (*GENERAL, *OPT_IN_BROWSERS, "wayback"):
        caps = get_engine(name).CAPABILITIES
        cls = type(name, (Stub,), {"NAME": name, "CAPABILITIES": caps})
        monkeypatch.setitem(_REGISTRY, name, lambda cls=cls: cls)
    return calls, replies, unavailable


def test_free_before_paid():
    assert GENERAL[-len(PAID) :] == tuple(PAID)
    assert GENERAL[GENERAL.index("jina") + 1] == PAID[0]
    assert GENERAL.index("pydoll") < GENERAL.index("crawl4ai") < GENERAL.index("jina")
    assert "camoufox" in GENERAL


async def test_quality_keeps_copies_last(ladder):
    calls, _, _ = ladder
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(mode="quality"))
    names = [name for name, *_ in calls]
    assert set(names[:-1]) == set(GENERAL)
    assert names[-2:] == ["keenable", "wayback"]
    assert names[:7] == [
        "requests",
        "impersonate",
        "exa",
        "jina",
        "firecrawl",
        "brightdata_unlocker_sync",
        "serper",
    ]


@pytest.mark.parametrize("extra", [{"policy": Policy(paid_allowed=False)}, {"max_cost_usd": 0}])
async def test_free_only(ladder, extra):
    calls, _, _ = ladder
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(extra=extra))
    assert [name for name, *_ in calls] == [
        "requests",
        "impersonate",
        "jina",
        "keenable",
        "wayback",
    ]


async def test_http_and_remote_caps(ladder):
    calls, replies, _ = ladder
    replies.update(exa=200)
    await scrape(URL)
    assert [cap for _, _, cap in calls] == [8, 8, 25]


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
    with pytest.raises(AllEnginesFailed) as err:
        await scrape(URL)
    assert err.value.reason == "dns"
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
        with pytest.raises(AllEnginesFailed) as err:
            await scrape(URL)
        assert err.value.reason == "not_found"
    assert [name for name, *_ in calls] == path


@pytest.mark.parametrize(
    "second", [ConnectionResetError(), ssl.SSLError(), httpx.ConnectTimeout("connect")]
)
async def test_same_ip_skips_to_jina_then_paid(ladder, second):
    calls, replies, _ = ladder
    replies.update(
        requests=httpx.ConnectError("refused"), impersonate=second, brightdata_unlocker_sync=200
    )
    result = await scrape(URL)
    assert [name for name, *_ in calls] == [
        "requests",
        "impersonate",
        "jina",
        "brightdata_unlocker_sync",
    ]
    assert result.engine == "brightdata_unlocker_sync"


@pytest.mark.parametrize(
    "proxy,second",
    [(None, 403), (None, ImportError()), ("http://proxy.example", ConnectionResetError())],
)
async def test_keep_local_readers(ladder, proxy, second):
    _, replies, _ = ladder
    replies.update(requests=httpx.ConnectError("refused"), impersonate=second, lightpanda=200)
    assert (await scrape(URL, ScrapeOptions(proxy=proxy, mode="quality"))).engine == "lightpanda"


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


async def test_reclassification_uses_remote_before_slow_browsers(ladder):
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
    assert [name for name, *_ in calls] == ["requests", "impersonate", "exa", "jina", "firecrawl"]
    assert calls[-2][0] == "jina"


async def test_automatic_free_steps_ignore_paid_keys(ladder, monkeypatch):
    _, replies, _ = ladder
    monkeypatch.setenv("JINA_API_KEY", "configured")
    monkeypatch.setenv("TWOCAPTCHA_API_KEY", "configured")
    seen = {}

    def record(name, status, opts):
        seen[name] = opts.extra
        return ScrapeResult(URL, "page", "page", None, name, 1, meta={"status_code": status})

    replies["cloakbrowser"] = lambda opts: record("cloakbrowser", 200, opts)
    replies["jina"] = lambda opts: record("jina", 403, opts)
    assert (await scrape(URL, ScrapeOptions(mode="quality"))).engine == "cloakbrowser"
    assert seen["cloakbrowser"]["2captcha_api_key"] is None
    assert seen["jina"]["jina_keyless"]


async def test_stealth_browsers_get_independent_deadlines(ladder):
    calls, replies, _ = ladder
    replies.update(scrapling_stealth=(403, 16000), cloakbrowser=200)
    assert (
        await scrape(URL, ScrapeOptions(timeout_s=120, mode="quality"))
    ).engine == "cloakbrowser"
    assert [(name, timeout) for name, _, timeout in calls[-4:]] == [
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
    replies.update(requests=ConnectionRefusedError(), impersonate=failure, crawl4ai=200)
    assert (await scrape(URL)).engine == "crawl4ai"


@pytest.mark.parametrize(
    "reply,tail,reason",
    [
        (403, "exa jina firecrawl brightdata_unlocker_sync serper keenable", "blocked"),
        (202, "exa jina scrapingdog keenable", "blocked"),
        (ssl.SSLCertVerificationError(), "selenium crawl4ai exa serper keenable", "tls"),
        (
            ConnectionRefusedError(),
            "jina brightdata_unlocker_sync serper keenable",
            "connection_refused",
        ),
        (
            ConnectionResetError(),
            "jina brightdata_unlocker_sync serper keenable",
            "connection_reset",
        ),
        (httpx.ConnectTimeout("slow"), "jina brightdata_unlocker_sync serper keenable", "timeout"),
        (
            RuntimeError("curl: (28) Connection timed out after 5000 milliseconds"),
            "jina brightdata_unlocker_sync serper keenable",
            "timeout",
        ),
        (
            RuntimeError("curl: (28) Operation timed out after 8000 milliseconds"),
            "crawl4ai scrapingdog jina serper keenable",
            "timeout",
        ),
        (httpx.ReadTimeout("slow"), "crawl4ai scrapingdog jina serper keenable", "timeout"),
        (502, "crawl4ai scrapingdog jina serper keenable", "server_error"),
        (
            RuntimeError("unexpected"),
            "lightpanda crawl4ai exa jina scrapingdog serper keenable",
            "unknown",
        ),
    ],
)
async def test_balanced_routes(ladder, reply, tail, reason):
    calls, replies, _ = ladder
    replies.update(requests=reply, impersonate=reply)
    with pytest.raises(AllEnginesFailed) as err:
        await scrape(URL)
    assert [name for name, *_ in calls] == ["requests", "impersonate", *tail.split(), "wayback"]
    assert err.value.reason == reason
    assert err.value.message and "\n" not in err.value.message


@pytest.mark.parametrize(
    "mode,order",
    [
        ("fast", "requests impersonate exa jina keenable"),
        (
            "copy_first",
            "exa keenable requests impersonate jina firecrawl brightdata_unlocker_sync serper",
        ),
        ("free", "requests impersonate jina scrapling_stealth camoufox keenable"),
    ],
)
async def test_modes(ladder, mode, order):
    calls, _, _ = ladder
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(mode=mode, allow_archive=False))
    assert [name for name, *_ in calls] == order.split()


async def test_shell_routes_to_browser(ladder):
    calls, replies, _ = ladder
    replies.update(
        requests=403,
        impersonate=lambda opts: ScrapeResult(
            URL, "app", "app", "<script>" + "x" * 2000 + "</script>", "impersonate", 1
        ),
        lightpanda=200,
    )
    result = await scrape(URL)
    assert result.meta["content_source"] == "live"
    assert [name for name, *_ in calls] == ["requests", "impersonate", "lightpanda"]


async def test_remote_connection_failure_goes_to_copies(ladder):
    calls, replies, _ = ladder
    replies.update(dict.fromkeys(["requests", "impersonate", "jina"], ConnectionRefusedError()))
    ages = []

    def cached_exa(opts):
        ages.append(opts.extra.get("exa_maxAgeHours"))
        return ScrapeResult(URL, "", "", None, "exa", 1)

    replies.update(exa=cached_exa, keenable=200)
    assert (await scrape(URL, ScrapeOptions(mode="quality"))).engine == "keenable"
    assert ages == [-1]
    assert [name for name, *_ in calls] == ["requests", "impersonate", "jina", "exa", "keenable"]


@pytest.mark.parametrize(
    "date,limit,winner",
    [("20010101000000", 365, "jina"), ("2000-05-01", None, "exa"), (None, 365, "exa")],
)
async def test_age_and_explicit_order(ladder, date, limit, winner):
    _, replies, _ = ladder
    replies.update(
        exa=lambda opts: ScrapeResult(
            URL, "old", "old", None, "exa", 1, meta={"content_source": "index", "copy_date": date}
        ),
        jina=200,
    )
    result = await scrape(
        URL, ScrapeOptions(mode="free", engines=("exa", "jina"), max_copy_age_days=limit)
    )
    assert result.engine == winner
    if not date:
        assert result.meta["copy_undated"]
    if winner == "jina":
        assert result.attempts[0].kind == "stale_copy"


async def test_budget_reason(ladder):
    with pytest.raises(AllEnginesFailed) as err:
        await scrape(URL, ScrapeOptions(extra={"max_engines": 1}))
    assert err.value.reason == "budget"


@pytest.mark.parametrize("mode", ["fast", "copy_first"])
async def test_polite_still_checks_requests_before_copies(ladder, mode):
    calls, replies, _ = ladder
    replies.update(exa=200, keenable=200)
    await scrape(URL, ScrapeOptions(mode=mode, polite=True))
    assert calls[0][0] == "requests"


async def test_wayback_single_attempt(ladder):
    from scrapefold import EngineError

    calls, replies, _ = ladder
    replies["wayback"] = EngineError("wayback", "limited", status_code=429, retry_after_s=0)
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(mode="fast"))
    assert [name for name, *_ in calls].count("wayback") == 1


@pytest.mark.parametrize(
    "mode,reply,tail",
    [
        ("fast", ssl.SSLCertVerificationError(), "selenium exa keenable"),
        ("free", 202, "jina scrapling_stealth camoufox keenable"),
        ("free", ssl.SSLCertVerificationError(), "selenium crawl4ai scrapling_stealth keenable"),
        ("free", ConnectionRefusedError(), "jina keenable"),
        ("free", 503, "crawl4ai selenium jina keenable"),
        ("free", RuntimeError(), "lightpanda crawl4ai jina keenable"),
    ],
)
async def test_mode_by_failure(ladder, mode, reply, tail):
    calls, replies, _ = ladder
    replies.update(requests=reply, impersonate=reply)
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(mode=mode, allow_archive=False))
    assert [name for name, *_ in calls] == ["requests", "impersonate", *tail.split()]


async def test_fast_does_not_pay_for_easy_pages(ladder):
    calls, replies, _ = ladder
    replies["requests"] = 200
    await scrape(URL, ScrapeOptions(mode="fast"))
    assert [name for name, *_ in calls] == ["requests"]


@pytest.mark.parametrize(
    "opts,age",
    [
        (ScrapeOptions(), 0),
        (ScrapeOptions(extra={"exa_maxAgeHours": 7}), 7),
        (ScrapeOptions(mode="copy_first"), -1),
        (ScrapeOptions(engines=("exa",)), None),
    ],
)
async def test_exa_age_policy(ladder, opts, age):
    _, replies, _ = ladder
    seen = []

    def record(call_opts):
        seen.append(call_opts.extra.get("exa_maxAgeHours"))
        return ScrapeResult(URL, "page", "page", None, "exa", 1)

    replies["exa"] = record
    await scrape(URL, opts)
    assert seen == [age]


@pytest.mark.parametrize("available", [True, False])
async def test_copy_reserve(ladder, available):
    calls, replies, unavailable = ladder
    if not available:
        unavailable.add("keenable")
    replies.update(
        requests=(403, 8000),
        impersonate=(403, 8000),
        exa=(403, 25000),
        jina=(403, 11000),
        firecrawl=200,
        keenable=200,
    )
    result = await scrape(URL)
    assert calls[3][2] == (11 if available else 19)
    assert result.engine == ("keenable" if available else "firecrawl")
    assert calls[-1][2] == 8


async def test_no_reserve_when_keyed_copy_exceeds_budget(ladder, monkeypatch):
    calls, replies, _ = ladder
    monkeypatch.setenv("KEENABLE_API_KEY", "configured")
    replies.update(requests=(403, 8000), impersonate=(403, 8000), jina=200)
    await scrape(URL, ScrapeOptions(timeout_s=30, extra={"max_cost_usd": 0}))
    assert calls[-1] == ("jina", URL, 14)


@pytest.mark.parametrize("blocked", [401, 403, 429])
@pytest.mark.parametrize("reverse", [False, True])
async def test_mixed_http_block_and_404(ladder, blocked, reverse):
    calls, replies, _ = ladder
    replies["requests"], replies["impersonate"] = (404, blocked) if reverse else (blocked, 404)
    with pytest.raises(AllEnginesFailed) as err:
        await scrape(URL)
    assert err.value.reason == "blocked"
    assert [name for name, *_ in calls[2:]] == [
        "exa",
        "jina",
        "firecrawl",
        "brightdata_unlocker_sync",
        "serper",
        "keenable",
        "wayback",
    ]


async def test_general_connect_limits(monkeypatch, httpx_mock):
    timeouts = []

    def session(**kwargs):
        timeouts.append(kwargs["timeout"])
        raise RuntimeError("offline")

    httpx_mock.add_exception(httpx.ConnectTimeout("connect"), url=URL)
    monkeypatch.setattr(get_engine("impersonate"), "is_available", lambda self: True)
    monkeypatch.setattr("scrapefold.engines.impersonate._session_class", lambda: session)
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(extra={"max_engines": 2}))
    timeout = httpx_mock.get_request().extensions["timeout"]
    assert (timeout["connect"], timeout["read"]) == (5, 8)
    assert timeouts == [(5, 3)]


@pytest.mark.parametrize("setting", ["", "unknown", "firecrawl"])
async def test_invalid_or_empty_extra_engines(ladder, monkeypatch, caplog, setting):
    calls, _, _ = ladder
    monkeypatch.setenv("SCRAPEFOLD_EXTRA_ENGINES", setting)
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(mode="free", allow_archive=False))
    assert [name for name, *_ in calls] == [
        "requests",
        "impersonate",
        "jina",
        "scrapling_stealth",
        "camoufox",
        "keenable",
    ]
    assert ("SCRAPEFOLD_EXTRA_ENGINES" in caplog.text) == bool(setting)
    if setting:
        assert setting in caplog.text


@pytest.mark.parametrize("mode", ["free", "balanced"])
async def test_host_browsers_and_explicit_override(ladder, monkeypatch, mode):
    calls, replies, _ = ladder
    monkeypatch.setenv("SCRAPEFOLD_EXTRA_ENGINES", " moli, fortress, moli ,camoufox ")
    replies["fortress"] = 200
    assert (await scrape(URL, ScrapeOptions(mode=mode))).engine == "fortress"
    names = [name for name, *_ in calls]
    assert names[-2:] == ["moli", "fortress"]
    assert names.count("moli") == 1
    assert names.count("camoufox") <= 1
    calls.clear()
    with pytest.raises(AllEnginesFailed):
        await scrape(URL, ScrapeOptions(engines=("requests",)))
    assert [name for name, *_ in calls] == ["requests"]


async def test_extra_browser_from_env_file(ladder, monkeypatch, tmp_path):
    _, replies, _ = ladder
    path = tmp_path / "env"
    path.write_text("SCRAPEFOLD_EXTRA_ENGINES=clearcote\n")
    path.chmod(0o600)
    monkeypatch.setenv("SCRAPEFOLD_ENV_FILE", str(path))
    monkeypatch.setenv("SCRAPEFOLD_EXTRA_ENGINES", "")
    monkeypatch.delenv("SCRAPEFOLD_EXTRA_ENGINES")
    replies["clearcote"] = 200
    assert (await scrape(URL)).engine == "clearcote"
