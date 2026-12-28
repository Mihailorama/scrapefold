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
import json
import os
import random
import re
import resource
import signal
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from urllib.parse import urlsplit

from scrapefold import ScrapeOptions, ScrapeResult, __version__, scrape
from scrapefold.crawler.polite import _domain
from scrapefold.detection import is_suspicious
from scrapefold.engines import get_engine, resolve_alias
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
    if result.is_empty() or not text.strip():
        return "empty"
    if result.meta.get("target_warning"):
        return "target_warning"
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
    cost = price(engine)
    start = time.monotonic()
    try:
        result = await adapter.scrape(url, opts)
        if (
            engine not in _LOCAL
            and result.meta.get("scraperapi_api_status", result.status_code) == 429
            and engine not in {"anysite", "brightdata_unlocker_sync", "flowda", "oxylabs"}
        ):
            reason = "provider_rate_limit"
        else:
            reason = score(result, phrase)
        if cost is not None and result.cost_usd:
            cost = result.cost_usd
    except EngineError as exc:
        reason = failure(engine, exc)
    return {
        "reason": reason,
        "seconds": round(time.monotonic() - start, 4),
        "peak_mb": peak_mb() if engine in _LOCAL else None,
        "cost_usd": cost,
    }


def isolated(engine: str, url: str, phrase: str | None) -> dict:
    # Each worker gets its own RSS high-water mark. Keep URLs out of argv and logs.
    start = time.monotonic()
    with subprocess.Popen(
        [sys.executable, __file__, "_worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as proc:
        try:
            output, _ = proc.communicate(json.dumps([engine, url, phrase]).encode(), TIMEOUT_S + 10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            return {
                "seconds": TIMEOUT_S,
                "wall_s": round(time.monotonic() - start, 4),
                "reason": "worker_timeout",
                "cost_usd": price(engine),
                "peak_mb": None,
            }
        except BaseException:
            os.killpg(proc.pid, signal.SIGKILL)
            raise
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


def compare(args: argparse.Namespace) -> None:
    engines = [resolve_alias(e.strip()) for e in args.engines.split(",")]
    if (
        len(set(engines)) != len(engines)
        or args.runs < 3
        or (args.limit is not None and args.limit < 1)
    ):
        raise ValueError("use distinct engines, at least three runs and a positive limit")
    pages = (private_pages(args.private) if args.private else PUBLIC)[: args.limit]
    if not pages:
        raise ValueError("empty corpus")
    for engine in engines:
        if not get_engine(engine)().is_available():
            raise ValueError(f"{engine} is unavailable")
    config = {
        "engines": engines,
        "runs": args.runs,
        "seed": args.seed,
        "pages": len(pages),
        "private": bool(args.private),
        "timeout_s": TIMEOUT_S,
        "corpus": hashlib.sha256(json.dumps(pages).encode()).hexdigest(),
        "versions": {e: versions(e) for e in engines},
    }
    rng = random.Random(args.seed)
    sites: dict[str, int] = {}
    finished = set()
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
        for run in range(1, args.runs + 1):
            for page, (system, url, phrase) in enumerate(pages, 1):
                site = sites.setdefault(_domain(urlsplit(url).hostname or ""), len(sites) + 1)
                for engine in rng.sample(engines, len(engines)):
                    if (run, page, engine) in finished:
                        continue
                    started = datetime.now(UTC).isoformat()
                    if allowed(engine, url):
                        data = isolated(engine, url, phrase)
                    else:
                        data = {
                            "reason": "policy",
                            "seconds": None,
                            "wall_s": 0,
                            "peak_mb": None,
                            "cost_usd": 0,
                        }
                    reason = data["reason"]
                    outcome = (
                        "not_comparable"
                        if reason in {"policy", "provider_rate_limit"}
                        else "failed"
                        if reason
                        else "opened"
                    )
                    row = dict(
                        config=config,
                        run=run,
                        page=page,
                        site=site,
                        system=system,
                        engine=engine,
                        date=started,
                        outcome=outcome,
                        **data,
                    )
                    out.write((json.dumps(row) + "\n").encode())
                    out.flush()


async def ladder(args: argparse.Namespace) -> None:
    opts = (
        ScrapeOptions(engines=tuple(args.engines.split(","))) if args.engines else ScrapeOptions()
    )
    sem = asyncio.Semaphore(args.workers)
    jobs = {s: [one(u, p, opts, sem) for u, p in sites] for s, sites in SITES.items()}
    results = {s: await asyncio.gather(*js) for s, js in jobs.items()}
    rows = [r | {"system": s} for s, rs in results.items() for r in rs]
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
    bench.add_argument("--limit", type=int)
    bench.add_argument("--private", type=Path)
    args = ap.parse_args()
    if args.command == "compare":
        compare(args)
    else:
        asyncio.run(ladder(args))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, RuntimeError, metadata.PackageNotFoundError) as exc:
        sys.exit(str(exc))
