import argparse
import asyncio
import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

from scrapefold import ScrapeResult
from scrapefold.engines.base import EngineError

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "bench_antibot.py"
_spec = importlib.util.spec_from_file_location("bench_antibot", _PATH)
assert _spec and _spec.loader
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)


def test_scoring_and_provider_limit():
    assert len(bench.PUBLIC) == 61 and len(bench.SITES) == 10
    assert not bench.allowed("firecrawl", "https://www.example.gov/")
    assert bench.price("requests") == 0
    assert bench.price("browserbase") is None
    assert bench.price("flowda") == 0.001
    result = ScrapeResult("https://example.org", "A real page", "A real page", None, "requests", 1)
    assert bench.score(result, None) is None
    assert bench.score(result, "REAL") is None
    assert bench.score(result, "missing") == "phrase_missing"
    result.meta["status_code"] = 429
    assert bench.score(result, None) == "http_429"
    assert bench.failure("requests", EngineError("requests", "", status_code=429)) == "http_429"
    assert (
        bench.failure("firecrawl", EngineError("firecrawl", "Rate limit exceeded"))
        == "provider_rate_limit"
    )


def test_resume_and_summary(tmp_path, monkeypatch):
    calls = []

    async def fetch(engine, url, phrase):
        calls.append((engine, url))
        reason = (
            "provider_rate_limit"
            if engine == "firecrawl" and url == bench.PUBLIC[0][1]
            else "empty"
            if engine == "firecrawl"
            else None
        )
        return dict(reason=reason, seconds=len(calls), wall_s=1, peak_mb=10, cost_usd=0.1)

    monkeypatch.setattr(bench, "isolated", fetch)
    monkeypatch.setattr(bench, "versions", lambda e: {})
    monkeypatch.setattr(bench.get_engine("firecrawl"), "is_available", lambda self: True)
    raw = tmp_path / "data.jsonl"
    args = argparse.Namespace(
        workers=4, out=raw, private=None, seed=5, runs=3, limit=2, engines="requests,firecrawl"
    )
    with pytest.raises(ValueError, match="at least three"):
        bench.compare(argparse.Namespace(**(vars(args) | {"runs": 2})))
    bench.compare(args)
    complete = raw.read_bytes()
    raw.write_bytes(b"".join(complete.splitlines(keepends=True)[:5]) + b'{"conf')
    calls.clear()
    with pytest.raises(ValueError):
        bench.read_experiment(raw)
    bench.compare(args)
    assert len(calls) == 7
    config, rows = bench.read_experiment(raw)
    expected = list(bench.schedule(config["engines"], 2, 3, 5))
    assert [
        (r["run"], r["page"], r["engine"]) for r in sorted(rows, key=lambda r: r["position"])
    ] == expected
    assert raw.read_bytes().startswith(b"".join(complete.splitlines(keepends=True)[:5]))
    with pytest.raises(ValueError, match="different experiment"):
        bench.compare(argparse.Namespace(**(vars(args) | {"workers": 1})))
    stats = bench.summarize(config, rows)
    [good] = stats["engines"]
    assert good["pages"] == good["opened"] == 2
    assert good["usd_per_open"] == 0.1
    assert good["ci95_low_pct"] == 34.24 and good["ci95_high_pct"] == 100
    assert stats["not_comparable"] == [dict(engine="firecrawl", provider_rate_limit_pages=1)]
    rates = {(r["engine"], r["corpus"]): r for r in bench.estimate(raw)}
    assert rates["requests", "private"]["hours"] == 0.2083
    public, private = bench.estimate(raw, "requests,firecrawl,flowda")
    assert public["calls"] == 543 and public["usd"] == 0.36
    assert private["hours"] == 0.625 and private["unmeasured"] == ["flowda"]
    assert private["workers"] == 4 and private["usd"] == 6
    assert bench.estimate(raw, "requests,selenium")[0]["hours"] is None
    assert rates["firecrawl", "public"]["calls"] == 180
    assert rates["firecrawl", "public"]["usd"] == 0.18
    assert rates["nimble", "private"]["usd"] is None
    assert stats["protection"][0]["opened_pct"] == 100
    raw.write_bytes(raw.read_bytes() + complete.splitlines(keepends=True)[0])
    with pytest.raises(ValueError, match="duplicate"):
        bench.read_experiment(raw)
    args.seed += 1
    with pytest.raises(ValueError, match="different experiment"):
        bench.compare(args)


def test_private_report_never_includes_host_or_small_cells(tmp_path: Path, monkeypatch):
    host = "private-canary.example.org"
    sites = tmp_path / "urls"
    raw = tmp_path / "data.jsonl"
    prefix = tmp_path / "public"
    args = argparse.Namespace(
        workers=4, out=raw, private=sites, seed=1, runs=3, limit=None, engines="requests"
    )

    async def fetch(engine, url, phrase):
        assert phrase is None
        return dict(
            reason=None, seconds=1, wall_s=1, peak_mb=10, cost_usd=0, text="canary text", url=url
        )

    monkeypatch.setattr(bench, "isolated", fetch)
    sites.write_text(
        "\n".join(
            [f"https://{host}/{i}" for i in range(10)] + [f"https://test{i}.org/" for i in range(9)]
        )
    )
    bench.compare(args)
    bench.write_summary(raw, prefix)
    for ext in (".md", ".json"):
        report = prefix.with_suffix(ext).read_text()
        assert "example.org" not in report and "https" not in report and "canary" not in report
    assert json.loads(prefix.with_suffix(".json").read_text()) == {
        "engines": [dict(engine="requests", sites=10, opened=10, opened_pct=100)]
    }
    config, rows = bench.read_experiment(raw)
    assert bench.summarize(config, [r for r in rows if r["site"] < 10]) == {"engines": []}
    for r in rows:
        if r["site"] == 1:
            r["outcome"] = "failed"
    assert bench.summarize(config, rows) == {"engines": []}


def test_ladder_stats():
    rows = [
        dict(
            engine="impersonate",
            elapsed_ms=120,
            cost_usd=0,
            attempts=[
                {"engine": "requests", "kind": "suspicious"},
                {"engine": "impersonate", "kind": "success"},
            ],
        ),
        dict(error="failed", reason="blocked", failures=["requests:error:private message"]),
    ]
    result = bench.ladder_stats(map(json.dumps, rows))
    assert result["opened_pct"] == 50
    assert result["winners"] == {"impersonate": 1}
    assert result["failures"] == {"blocked": 1}
    assert result["attempt_kinds"] == {"error": 1, "success": 1, "suspicious": 1}
    assert result["median_winner_ms"] == 120 and result["reported_winner_usd"] == 0


def test_seeded_starts_and_resource_limits(tmp_path, monkeypatch):
    engines = ["requests", "scrapling_fast", "selenium", "camoufox"]
    urls = [
        f"https://{host}/"
        for host in (
            "a.example.org",
            "b.example.org",
            "one.net",
            "two.net",
            "three.net",
            "four.net",
        )
    ]
    starts = []
    active = set()
    counts = Counter()
    peaks = Counter()

    async def fetch(engine, url, phrase):
        site = "example.org" if "example.org" in url else url
        assert site not in active
        active.add(site)
        browser = engine in {"selenium", "camoufox"}
        counts[browser] += 1
        peaks[browser] = max(peaks[browser], counts[browser])
        starts.append((url, engine))
        await asyncio.sleep(0)
        counts[browser] -= 1
        active.remove(site)
        return dict(reason=None, seconds=1, wall_s=1, peak_mb=10, cost_usd=0)

    monkeypatch.setattr(bench, "isolated", fetch)
    monkeypatch.setattr(bench, "versions", lambda e: {})
    for engine in engines:
        monkeypatch.setattr(bench.get_engine(engine), "is_available", lambda self: True)
    sites = tmp_path / "urls"
    sites.write_text("\n".join(urls))
    args = argparse.Namespace(
        out=tmp_path / "data.jsonl",
        private=sites,
        seed=96,
        runs=3,
        workers=2,
        limit=None,
        engines=",".join(engines),
    )
    bench.compare(args)
    assert peaks == {False: 2, True: 1}
    assert starts == [(urls[p - 1], e) for _, p, e in bench.schedule(engines, len(urls), 3, 96)]
    with pytest.raises(ValueError, match="positive"):
        bench.compare(argparse.Namespace(**(vars(args) | {"workers": 0})))


def test_throttling_precedes_pairing_and_policy_never_disqualifies():
    engines = ["requests", "firecrawl", "flowda"]
    config = dict(engines=engines, pages=61, private=False)
    rows = []
    for _, page, engine in bench.schedule(engines, 61, 3, 96):
        reason = None
        if engine == "firecrawl" and page <= 50:
            reason = "provider_rate_limit"
        if engine == "flowda" and page > 51:
            reason = "policy"
        rows.append(
            dict(
                engine=engine,
                page=page,
                site=page,
                system="test",
                reason=reason,
                outcome="not_comparable" if reason else "opened",
                seconds=1,
                cost_usd=0,
                peak_mb=None,
            )
        )
    stats = bench.summarize(config, rows)
    assert stats["not_comparable"] == [dict(engine="firecrawl", provider_rate_limit_pages=50)]
    assert stats["coverage"] == [dict(dropped_pages=10)]
    assert [(r["engine"], r["pages"]) for r in stats["engines"]] == [
        ("requests", 51),
        ("flowda", 51),
    ]
    assert all(r["unique_pages"] == 0 for r in stats["engines"])
    # Exactly 10% remains eligible even with repeated throttles and policy skips.
    subset = [r for r in rows if 51 <= r["page"] <= 60 and r["engine"] != "firecrawl"]
    for r in subset:
        if r["engine"] == "flowda" and r["page"] == 52:
            r["reason"] = "provider_rate_limit"
    stats = bench.summarize(dict(config, engines=["requests", "flowda"], pages=10), subset)
    assert "not_comparable" not in stats
    assert stats["coverage"] == [dict(dropped_pages=9)]
    assert stats["engines"][1]["provider_rate_limits"] == 3


def test_projected_hours_respects_browser_and_site_limits():
    config = dict(workers=4, runs=3, seed=1)
    times = dict(selenium=3600, camoufox=3600, requests=3600)
    assert bench.projected_hours(config, ["selenium", "camoufox"], [1, 2], set(), times) == 12
    assert bench.projected_hours(config, ["requests"], [1, 1, 1, 1], set(), times) == 12
    assert bench.projected_hours(config, ["requests"], [1, 2, 3, 4], set(), times) == 3
