"""Anti-bot benchmark: 61 pages in 10 protection groups (SCRAPEFOLD-17, SCRAPEFOLD-96).

Corpus and pass phrases from Belluxx/sharp-search tests/bots.py (MIT,
https://github.com/Belluxx/sharp-search). See docs/tools/benchmark-method.md.
Without a subcommand, run the original ladder benchmark.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import heapq
import json
import math
import os
import random
import re
import resource
import signal
import statistics
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import suppress
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit

from scrapefold import ScrapeOptions, ScrapeResult, __version__, scrape
from scrapefold.crawler.polite import _domain
from scrapefold.detection import is_suspicious
from scrapefold.engines import get_engine, list_engine_names, resolve_alias
from scrapefold.engines.base import EngineError
from scrapefold.ladders import classify_url, get_default_policy
from scrapefold.router import _LOCAL

WORKERS = 5
TIMEOUT_S = 120

SITES = {
    "Cloudflare": [
        (
            "https://stackoverflow.com/questions/11227809/why-is-processing-a-sorted-array-faster-than-processing-an-unsorted-array",
            "branch prediction",
        ),
        ("https://www.npmjs.com/package/react", "JavaScript library"),
        ("https://www.glassdoor.com/Overview/Working-at-Google-EI_IE9079.11,17.htm", "Google"),
        ("https://www.crunchbase.com/organization/anthropic", "Anthropic"),
        ("https://www.economist.com/the-world-in-brief", "world in brief"),
        (
            "https://www.scrapingcourse.com/cloudflare-challenge",
            "You bypassed the Cloudflare challenge",
        ),
        ("https://www.indeed.com/jobs?q=python+developer", "Python Developer"),
        ("https://medium.com/tag/programming", "Programming"),
        ("https://genius.com/Queen-bohemian-rhapsody-lyrics", "Galileo"),
        ("https://www.coinbase.com/price/bitcoin", "About Bitcoin"),
        ("https://www.trovaprezzi.it/prezzo_ferramenta_scheda_caldaia_baxi.aspx", "Baxi"),
        ("https://www.idealista.it/", "appartamenti"),
        ("https://www.researchgate.net/topic/Machine-Learning", "Machine Learning"),
        ("https://www.quora.com/What-is-Python", "programming language"),
        ("https://www.mediaworld.it/", "Elettrodomestici"),
        ("https://www.manomano.it/", "fai da te"),
    ],
    "Akamai": [
        ("https://www.nike.com/w/mens-shoes-nik1zy7ok", "Sneakers"),
        ("https://www.adidas.com/us/men-shoes", "Shoes"),
        ("https://www.homedepot.com/b/Tools-Power-Tools/N-5yc1vZc298", "Power Tools"),
        ("https://www.ebay.com/sch/i.html?_nkw=lego", "LEGO"),
        ("https://www.delta.com/us/en/flight-deals/overview", "Flight Deals"),
        ("https://www.washingtonpost.com/technology/", "Technology"),
        (
            "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000320193&type=10-K",
            "Apple Inc",
        ),
        ("https://www.idealo.it/", "Confronta"),
    ],
    "DataDome": [
        ("https://www.leboncoin.fr/recherche?text=velo", "Annonces"),
        ("https://www.nytimes.com/section/technology", "Technology"),
        ("https://www.thefork.com/restaurants/paris-c415144", "restaurant"),
        ("https://www.etsy.com/search?q=ceramic+mug", "mug"),
        ("https://www.tripadvisor.com/Tourism-g187791-Rome_Lazio-Vacations.html", "Rome"),
        ("https://www.yelp.com/search?find_desc=pizza&find_loc=New+York%2C+NY", "Pizza"),
        ("https://www.reuters.com/technology/", "Technology"),
        ("https://www.g2.com/products/slack/reviews", "Slack"),
        ("https://www.subito.it/annunci-italia/vendita/usato/?q=caldaia", "annunci"),
        ("https://www.leroymerlin.it/", "Giardino"),
        ("https://www.immobiliare.it/vendita-case/roma/", "Roma"),
    ],
    "PerimeterX": [
        ("https://www.zillow.com/seattle-wa/", "Homes For Sale"),
        ("https://www.walmart.com/search?q=lego", "LEGO"),
        ("https://www.fiverr.com/search/gigs?query=logo+design", "logo design"),
        ("https://www.bloomberg.com/quote/AAPL:US", "Apple"),
        ("https://seekingalpha.com/symbol/AAPL", "Apple"),
        (
            "https://www.skyscanner.net/flights-to/rome/cheap-flights-to-rome.html",
            "Flights to Rome",
        ),
    ],
    "Kasada": [
        ("https://arcteryx.com/us/en/c/mens/shell-jackets", "Jacket"),
        ("https://www.realestate.com.au/buy/in-sydney,+nsw+2000/list-1", "Sydney"),
        ("https://www.chewy.com/b/dog-food-332", "Dog Food"),
    ],
    "AWS WAF": [
        ("https://www.imdb.com/title/tt0111161/", "Shawshank"),
        ("https://www.trustpilot.com/review/www.amazon.com", "TrustScore"),
        ("https://www.redfin.com/city/16163/WA/Seattle", "Seattle"),
    ],
    "Imperva": [
        ("https://www.pokemoncenter.com/category/plush", "Plush"),
        ("https://www.coles.com.au/browse/fruit-vegetables", "Fruit"),
    ],
    "Anubis": [
        ("https://lore.kernel.org/lkml/", "PATCH"),
        ("https://sourceware.org/bugzilla/describecomponents.cgi?product=glibc", "libc"),
        ("https://trac.ffmpeg.org/wiki/Encode/H.264", "libx264"),
    ],
    "Fastly": [
        ("https://www.jstor.org/subject/computerscience", "Computer Science"),
    ],
    "In-house": [
        ("https://www.reddit.com/r/programming/", "/r/programming/comments/"),
        ("https://www.linkedin.com/company/microsoft", "followers"),
        ("https://www.amazon.com/s?k=mechanical+keyboard", "results for"),
        ("https://www.amazon.it/s?k=scheda+caldaia+baxi", "Baxi"),
        ("https://www.google.com/search?q=wikipedia", "wikipedia.org"),
        ("https://www.bing.com/search?q=wikipedia", "wikipedia.org"),
        ("https://duckduckgo.com/html/?q=wikipedia", "wikipedia.org"),
        ("https://www.expedia.com/Rome-Hotels.d179899.Travel-Guide-Hotels", "Rome"),
    ],
}


async def one(url: str, phrase: str, opts: ScrapeOptions, sem: asyncio.Semaphore) -> dict:
    async with sem:
        t0 = time.monotonic()
        try:
            res = await asyncio.wait_for(scrape(url, opts), TIMEOUT_S)
            text = f"{res.markdown}\n{res.text}"
            ok = phrase.lower() in text.lower()
            why = (
                None if ok else ("empty page" if not text.strip() else " ".join(text.split())[:120])
            )
            engine = res.engine
        except Exception as error:
            ok, why, engine = False, f"{type(error).__name__}: {error}"[:200], None
        return {
            "url": url,
            "ok": ok,
            "seconds": round(time.monotonic() - t0, 2),
            "engine": engine,
            "why": why,
        }


def peak_mb() -> int:
    own = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    kids = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return (own + kids) // (1024**2 if sys.platform == "darwin" else 1024)


PUBLIC = [(system, url, phrase) for system, pages in SITES.items() for url, phrase in pages]
# Explicit placeholders, contact-sales rates and a routing ceiling are not prices.
UNPRICED = {"cloudflare", "oxylabs", "scrapingdog_dedicated", "treg", "twingly"}


def price(engine: str) -> float | None:
    if engine in _LOCAL or engine == "wayback":
        return 0.0
    caps = get_engine(engine).CAPABILITIES
    if engine in UNPRICED or caps.billing_unit not in {"call", "page"}:
        return None
    return caps.estimated_cost_usd or None


def versions(engine: str) -> dict:
    packages = {"httpx", *get_engine(engine).REQUIRES_MODULES}
    names = {"firecrawl": "firecrawl-py", "pydoll": "pydoll-python"}
    return {
        "scrapefold": __version__,
        **{p: metadata.version(names.get(p, p)) for p in sorted(packages)},
    }


def score(result: ScrapeResult, phrase: str | None) -> str | None:
    text = f"{result.markdown}\n{result.text}"
    if result.meta.get("target_warning"):
        return "target_warning"
    if result.is_empty() or not text.strip():
        return "empty"
    if is_suspicious(result):
        status = result.status_code
        return f"http_{status}" if status and (status == 202 or status >= 400) else "suspicious"
    if phrase and phrase.lower() not in text.lower():
        return "phrase_missing"
    return None


def failure(engine: str, error: EngineError) -> str:
    cause = error.cause or error.__cause__
    if engine not in _LOCAL and (
        error.status_code == 429
        or getattr(cause, "status_code", None) == 429
        or (error.status_code == 503 and error.retry_after_s is not None)
        or re.search(r"\b429\b|rate[ _-]?limit|too many requests", error.message, re.I)
    ):
        return "provider_rate_limit"
    if error.status_code:
        return f"http_{error.status_code}"
    return "timeout" if isinstance(cause, TimeoutError) else type(cause or error).__name__


async def measure(engine: str, url: str, phrase: str | None) -> dict:
    adapter = get_engine(engine)()
    opts = ScrapeOptions(
        engines=(engine,),
        timeout_s=TIMEOUT_S,
        skip_cache=True,
        include_links=False,
        extra={"2captcha_api_key": ""},
    )
    reason: str | None
    cost = price(engine)
    start = time.monotonic()
    try:
        result = await adapter.scrape(url, opts)
        # Some adapters map the target status to status_code even for a successful API call.
        if (
            engine not in _LOCAL
            and result.meta.get("scraperapi_api_status", result.status_code) == 429
            and engine
            not in {"anysite", "brightdata_unlocker_sync", "firecrawl", "flowda", "oxylabs"}
        ):
            reason = "provider_rate_limit"
        else:
            reason = score(result, phrase)
        if engine in {"keenable", "treg"} or (cost is not None and result.cost_usd):
            cost = result.cost_usd
    except EngineError as exc:
        reason = failure(engine, exc)
    return {
        "reason": reason,
        "seconds": round(time.monotonic() - start, 4),
        "peak_mb": peak_mb() if engine in _LOCAL else None,
        "cost_usd": cost,
    }


async def isolated(engine: str, url: str, phrase: str | None) -> dict:
    # Each worker gets its own RSS high-water mark. Keep URLs out of argv and logs.
    start = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        __file__,
        "_worker",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        async with asyncio.timeout(TIMEOUT_S + 10):
            output, _ = await proc.communicate(json.dumps([engine, url, phrase]).encode())
    except TimeoutError:
        return {
            "seconds": TIMEOUT_S,
            "wall_s": round(time.monotonic() - start, 4),
            "reason": "worker_timeout",
            "cost_usd": price(engine),
            "peak_mb": None,
        }
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()
    if proc.returncode:
        raise RuntimeError(f"{engine} worker exited {proc.returncode}, resume after fixing it")
    return json.loads(output.splitlines()[-1]) | {"wall_s": round(time.monotonic() - start, 4)}


def private_pages(path: Path) -> list:
    pages = []
    for line, raw in enumerate(path.read_text().splitlines(), 1):
        url = raw.strip()
        if not url:
            continue
        parts = urlsplit(url)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
        ):
            raise ValueError(f"invalid private URL on line {line}")
        pages.append((None, url, None))
    return pages


def allowed(engine: str, url: str) -> bool:
    caps = get_engine(engine).CAPABILITIES
    return get_default_policy(classify_url(url)).paid_allowed or not (
        caps.requires_api_key or caps.estimated_cost_usd
    )


def local_browser(engine: str) -> bool:
    return engine in _LOCAL and get_engine(engine).CAPABILITIES.js_rendering


def schedule(
    engines: list[str], pages: int, runs: int, seed: int
) -> Iterable[tuple[int, int, str]]:
    rng = random.Random(seed)
    for run in range(1, runs + 1):
        # Visit every page once before starting its next engine.
        orders = [rng.sample(engines, len(engines)) for _ in range(pages)]
        for wave in zip(*orders, strict=True):
            for page, engine in enumerate(wave, 1):
                yield run, page, engine


def append_result(out: BinaryIO, row: dict, data: dict) -> None:
    reason = data["reason"]
    outcome = (
        "not_comparable"
        if reason in {"policy", "provider_rate_limit"}
        else "failed"
        if reason
        else "opened"
    )
    out.write((json.dumps(dict(row, outcome=outcome, **data)) + "\n").encode())
    out.flush()


async def dispatch(config: dict, pages: list, finished: set, out: BinaryIO) -> None:
    pending: dict[asyncio.Task, dict] = {}
    sites: dict[str, int] = {}
    browsers = {e for e in config["engines"] if local_browser(e)}

    async def collect() -> None:
        done, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            append_result(out, pending.pop(task), task.result())

    jobs = schedule(config["engines"], len(pages), config["runs"], config["seed"])
    for position, (run, page, engine) in enumerate(jobs, 1):
        system, url, phrase = pages[page - 1]
        site = sites.setdefault(_domain(urlsplit(url).hostname or ""), len(sites) + 1)
        if (run, page, engine) in finished:
            continue
        browser = engine in browsers
        capacity = 1 if browser else config["workers"]
        # Never let a later job overtake the next seeded start.
        while (
            any(r["site"] == site for r in pending.values())
            or sum((r["engine"] in browsers) == browser for r in pending.values()) >= capacity
        ):
            await collect()
        row = dict(
            config=config,
            position=position,
            run=run,
            page=page,
            site=site,
            system=system,
            engine=engine,
            date=datetime.now(UTC).isoformat(),
        )
        if allowed(engine, url):
            pending[asyncio.create_task(isolated(engine, url, phrase))] = row
        else:
            append_result(
                out, row, dict(reason="policy", seconds=None, wall_s=0, peak_mb=None, cost_usd=0)
            )
    while pending:
        await collect()


def compare(args: argparse.Namespace) -> None:
    engines = [resolve_alias(e.strip()) for e in args.engines.split(",")]
    if (
        len(set(engines)) != len(engines)
        or args.runs < 3
        or (args.limit is not None and args.limit < 1)
    ):
        raise ValueError("use distinct engines, at least three runs and a positive limit")
    if args.workers < 1:
        raise ValueError("workers must be positive")
    pages = (private_pages(args.private) if args.private else PUBLIC)[: args.limit]
    if not pages:
        raise ValueError("empty corpus")
    for engine in engines:
        if not get_engine(engine)().is_available():
            raise ValueError(f"{engine} is unavailable")
    config = {
        "engines": engines,
        "runs": args.runs,
        "workers": args.workers,
        "seed": args.seed,
        "pages": len(pages),
        "private": bool(args.private),
        "timeout_s": TIMEOUT_S,
        "corpus": hashlib.sha256(json.dumps(pages).encode()).hexdigest(),
        "versions": {e: versions(e) for e in engines},
    }
    finished: set[tuple[int, int, str]] = set()
    with args.out.open("a+b") as out:
        fcntl.flock(out, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out.seek(0)
        while line := out.readline():
            if not line.endswith(b"\n"):
                # Only discard a torn last write after a valid record.
                if not finished:
                    raise ValueError("invalid first record")
                out.truncate(out.tell() - len(line))
                break
            row = json.loads(line)
            if row["config"] != config:
                raise ValueError("different experiment, use a fresh output file")
            key = row["run"], row["page"], row["engine"]
            if key in finished:
                raise ValueError("duplicate experiment row")
            finished.add(key)
        asyncio.run(dispatch(config, pages, finished, out))


def read_experiment(path: Path) -> tuple[dict, list[dict]]:
    rows: list[dict] = []
    config: dict = {}
    names = set(list_engine_names())
    seen = set()
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            if not rows:
                config = row["config"]
            key = row["engine"], row["run"], row["page"]
            if (
                row.pop("config") != config
                or key in seen
                or key[0] not in config["engines"]
                or key[0] not in names
                or not 1 <= key[1] <= config["runs"]
                or not 1 <= key[2] <= config["pages"]
                or row["outcome"] not in {"opened", "failed", "not_comparable"}
            ):
                raise ValueError("invalid, duplicate or mixed experiment rows")
            seen.add(key)
            rows.append(row)
    if not rows or len(rows) != len(config["engines"]) * config["runs"] * config["pages"]:
        raise ValueError("incomplete experiment, resume compare first")
    return config, rows


def pct(count: int, total: int) -> float | None:
    return round(100 * count / total, 2) if total else None


def wilson(opened: int, total: int) -> tuple[float, float] | None:
    if not total:
        return None
    z = 1.96
    center = opened + z * z / 2
    delta = z * math.sqrt(opened * (1 - opened / total) + z * z / 4)
    return (
        round(100 * (center - delta) / (total + z * z), 2),
        round(100 * (center + delta) / (total + z * z), 2),
    )


def summarize(config: dict, rows: list[dict]) -> dict:
    private = config["private"]
    report: dict[str, list] = {"engines": []}
    # Count distinct pages across runs. Policy skips never count against an engine.
    throttled: dict[str, set[int]] = defaultdict(set)
    sites = {}
    for r in rows:
        sites[r["page"]] = r["site"]
        if r["reason"] == "provider_rate_limit":
            throttled[r["engine"]].add(r["page"])

    def publishable(pages: set[int]) -> bool:
        if not private:
            return True
        affected = {sites[p] for p in pages}
        rest = set(sites.values()) - affected
        return len(affected) >= 10 and (not rest or len(rest) >= 10)

    removed = {e for e, pages in throttled.items() if 10 * len(pages) > config["pages"]}
    for engine in sorted(removed):
        affected = throttled[engine]
        if publishable(affected):
            report.setdefault("not_comparable", []).append(
                dict(engine=engine, provider_rate_limit_pages=len(affected))
            )
    # Pair only the engines still in the comparison.
    excluded = {
        r["page"] for r in rows if r["engine"] not in removed and r["outcome"] == "not_comparable"
    }
    if publishable(excluded):
        report["coverage"] = [dict(dropped_pages=len(excluded))]
    groups: dict[str, list] = defaultdict(list)
    units: dict[int, str] = {}
    limits = Counter(r["engine"] for r in rows if r["reason"] == "provider_rate_limit")
    for row in rows:
        if row["engine"] not in removed and row["page"] not in excluded:
            unit = row["site"] if private else row["page"]
            units[unit] = row["system"]
            groups[row["engine"]].append((unit, row))
    total = len(units)
    winners: dict[str, set] = {}
    for engine in config["engines"]:
        if engine in removed:
            continue
        attempts = groups[engine]
        votes: Counter = Counter()
        for unit, r in attempts:
            votes[unit] += 1 if r["outcome"] == "opened" else -1
        winners[engine] = {u for u, v in votes.items() if v > 0}
        opened = len(winners[engine])
        if private and (total < 10 or 0 < opened < 10 or 0 < total - opened < 10):
            continue
        stats = {
            "engine": engine,
            "sites" if private else "pages": total,
            "opened": opened,
            "opened_pct": pct(opened, total),
        }
        report["engines"].append(stats)
        if private:
            continue
        times = sorted(r["seconds"] for _, r in attempts)
        costs = [r["cost_usd"] for _, r in attempts]
        successes = sum(r["outcome"] == "opened" for _, r in attempts)
        ci = wilson(opened, total)
        stats.update(
            ci95_low_pct=ci[0] if ci else None,
            ci95_high_pct=ci[1] if ci else None,
            attempts=len(times),
            successful_attempts=successes,
            not_comparable=sum(
                r["engine"] == engine and r["outcome"] == "not_comparable" for r in rows
            ),
            provider_rate_limits=limits[engine],
            median_s=round(statistics.median(times), 4) if times else None,
            p90_s=times[math.ceil(0.9 * len(times)) - 1] if times else None,
            peak_mb=max(
                (r["peak_mb"] for _, r in attempts if r["peak_mb"] is not None), default=None
            ),
            usd_per_open=round(sum(costs) / successes, 8)
            if successes and None not in costs
            else None,
        )
        for system, count in Counter(units.values()).items():
            hits = sum(units[u] == system for u in winners[engine])
            report.setdefault("protection", []).append(
                dict(
                    engine=engine,
                    system=system,
                    pages=count,
                    opened=hits,
                    opened_pct=pct(hits, count),
                )
            )
    if not private and len(winners) > 1:
        counts = Counter(unit for pages in winners.values() for unit in pages)
        for stat in report["engines"]:
            stat["unique_pages"] = sum(counts[u] == 1 for u in winners[stat["engine"]])
    return report


def write_summary(path: Path, prefix: Path) -> None:
    if path.resolve() in {Path(f"{prefix}.json").resolve(), Path(f"{prefix}.md").resolve()}:
        raise ValueError("summary would overwrite raw data")
    report = summarize(*read_experiment(path))
    lines = []
    for title, table in report.items():
        lines.append(f"## {title.replace('_', ' ').title()}\n")
        if not table:
            lines.append("No reportable groups.\n")
            continue
        lines.append("| " + " | ".join(table[0]) + " |")
        lines.append("|" + "---|" * len(table[0]))
        for row in table:
            lines.append(
                "| " + " | ".join("—" if v is None else str(v) for v in row.values()) + " |"
            )
        lines.append("")
    Path(f"{prefix}.json").write_text(json.dumps(report, indent=2) + "\n")
    Path(f"{prefix}.md").write_text("\n".join(lines))


def ladder_stats(lines: Iterable[str]) -> dict:
    """Aggregate batch JSONL without retaining page fields or error messages."""
    pages = 0
    winners: Counter = Counter()
    failures: Counter = Counter()
    attempts: Counter = Counter()
    times, costs = [], []
    names = set(list_engine_names())
    for line in lines:
        row = json.loads(line)
        pages += 1
        for attempt in row.get("attempts", []):
            attempts[attempt["kind"]] += 1
        if "error" in row:
            failures[row.get("reason", "unknown")] += 1
            if not row.get("attempts"):
                for entry in row.get("failures", []):
                    name, _, kind = entry.partition(":")
                    if name in names:
                        attempts[kind.partition(":")[0]] += 1
            continue
        winners[row["engine"]] += 1
        if row.get("elapsed_ms") is not None:
            times.append(row["elapsed_ms"])
        if row.get("cost_usd") is not None:
            costs.append(row["cost_usd"])
    return dict(
        pages=pages,
        opened=winners.total(),
        opened_pct=pct(winners.total(), pages),
        winners=winners,
        failures=failures,
        attempt_kinds=attempts,
        timed_winners=len(times),
        median_winner_ms=statistics.median(times) if times else None,
        winners_with_cost_field=len(costs),
        reported_winner_usd=round(sum(costs), 8) if costs else None,
    )


def projected_hours(
    config: dict, engines: list[str], sites: list, skips: set, times: dict
) -> float:
    # Replay the dispatch constraints with a clock for each worker and site.
    lanes = {False: [0.0] * config.get("workers", 1), True: [0.0]}
    browsers = {e for e in engines if local_browser(e)}
    available: dict = defaultdict(float)
    start = 0.0
    for _, page, engine in schedule(engines, len(sites), config["runs"], config["seed"]):
        site = sites[page - 1]
        lane = lanes[engine in browsers]
        start = max(start, available[site], lane[0])
        if (engine, page) not in skips:
            available[site] = start + times[engine]
            heapq.heapreplace(lane, available[site])
    return round(max(available.values()) / 3600, 4)


def estimate(path: Path, selection: str | None = None) -> list[dict]:
    config, rows = read_experiment(path)
    if config["private"]:
        raise ValueError("use a public calibration run")
    samples: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row["seconds"] is not None:
            samples[row["engine"]].append(row["wall_s"])
    means = {e: statistics.mean(ts) for e, ts in samples.items()}
    groups = [[e] for e in list_engine_names()]
    if selection is not None:
        engines = [resolve_alias(e.strip()) for e in selection.split(",")]
        if len(set(engines)) != len(engines) or not set(engines) <= set(list_engine_names()):
            raise ValueError("select distinct registered engines")
        groups = [engines]
    public = [_domain(urlsplit(url).hostname or "") for _, url, _ in PUBLIC]
    results = []
    for group in groups:
        times = means.copy()
        missing = [e for e in group if e not in means]
        if selection:
            for e in missing:
                pool = [
                    t
                    for name, ts in samples.items()
                    if local_browser(name) == local_browser(e)
                    for t in ts
                ]
                if pool:
                    times[e] = statistics.mean(pool)
        for corpus, sites in (("public", public), ("private", list(range(1000)))):
            skips = {
                (e, p)
                for e in group
                for p, (_, url, _) in enumerate(PUBLIC, 1)
                if corpus == "public" and not allowed(e, url)
            }
            counts = {e: len(sites) * config["runs"] for e in group}
            for engine, _ in skips:
                counts[engine] -= config["runs"]
            costs = {e: price(e) for e in group}
            unknown = [e for e, rate in costs.items() if rate is None and counts[e]]
            subtotal = round(
                sum(counts[e] * rate for e, rate in costs.items() if rate is not None), 6
            )
            hours = (
                projected_hours(config, group, sites, skips, times)
                if all(e in times for e in group)
                else None
            )
            results.append(
                dict(
                    engine=",".join(group),
                    corpus=corpus,
                    calls=sum(counts.values()),
                    workers=config.get("workers", 1),
                    hours=hours,
                    unmeasured=missing,
                    usd=None if unknown else subtotal,
                    known_usd=subtotal,
                    unpriced=unknown,
                )
            )
    return results


async def ladder(args: argparse.Namespace) -> None:
    opts = (
        ScrapeOptions(engines=tuple(args.engines.split(","))) if args.engines else ScrapeOptions()
    )
    sem = asyncio.Semaphore(args.workers)
    jobs = {s: [one(u, p, opts, sem) for u, p in sites] for s, sites in SITES.items()}
    results = {s: await asyncio.gather(*js) for s, js in jobs.items()}
    rows: list[dict] = [r | {"system": s} for s, rs in results.items() for r in rs]
    total, passed = len(rows), sum(r["ok"] for r in rows)
    for s, rs in results.items():
        print(
            f"  {s:<12}{''.join('✓' if r['ok'] else '✗' for r in rs):<17}{sum(r['ok'] for r in rs)}/{len(rs)}"
        )
    for r in rows:
        if not r["ok"]:
            print(
                f"  ✗ {r['system']:<11} {urlsplit(r['url']).hostname:<28} {r['why']}",
                file=sys.stderr,
            )
    summary = {
        "passed": passed,
        "total": total,
        "pct": passed * 100 // total,
        "median_fetch_s": statistics.median(r["seconds"] for r in rows if r["ok"])
        if passed
        else None,
        "peak_mb": peak_mb(),
        "engines": args.engines or "default ladder",
    }
    print(json.dumps(summary))
    if args.out:
        with open(args.out, "w") as f:
            json.dump({"summary": summary, "rows": rows}, f, indent=1)


def main() -> None:
    if sys.argv[1:] == ["_worker"]:
        print(json.dumps(asyncio.run(measure(*json.load(sys.stdin)))))
        return
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--engines", help="comma-separated ladder override")
    ap.add_argument("--out", help="write ladder JSON here")
    ap.add_argument("--workers", type=int, default=WORKERS, help="parallel ladder fetches")
    commands = ap.add_subparsers(dest="command")
    bench = commands.add_parser("compare")
    bench.add_argument("--engines", required=True)
    bench.add_argument("--out", type=Path, required=True)
    bench.add_argument("--runs", type=int, default=3)
    bench.add_argument("--seed", type=int, default=96)
    bench.add_argument("--workers", type=int, default=4, help="parallel non-browser attempts")
    bench.add_argument("--limit", type=int)
    bench.add_argument("--private", type=Path)
    summary = commands.add_parser("summary")
    summary.add_argument("raw", type=Path)
    summary.add_argument("--out", type=Path, required=True, help="prefix for .md and .json")
    projection = commands.add_parser("estimate")
    projection.add_argument("raw", type=Path)
    projection.add_argument("--engines", help="project one joint comparison of these engines")
    commands.add_parser("production").add_argument("batch", type=Path)
    args = ap.parse_args()
    if args.command == "compare":
        compare(args)
    elif args.command == "summary":
        write_summary(args.raw, args.out)
    elif args.command == "estimate":
        print(json.dumps(estimate(args.raw, args.engines), indent=2))
    elif args.command == "production":
        with args.batch.open() as stream:
            print(json.dumps(ladder_stats(stream), indent=2))
    else:
        asyncio.run(ladder(args))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, RuntimeError, metadata.PackageNotFoundError) as exc:
        sys.exit(str(exc))
