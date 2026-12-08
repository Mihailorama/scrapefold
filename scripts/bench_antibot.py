"""Anti-bot benchmark: fetch 64 pages behind 11 bot-detection systems, score, time and memory.

Corpus and pass rule come from Belluxx/sharp-search tests/bots.py (MIT,
https://github.com/Belluxx/sharp-search), so the numbers compare with its published table.
A page passes if its text contains a phrase from the page's own content, which a block page lacks.
Sites also judge the IP address, so scores differ between networks and runs. SCRAPEFOLD-17.

Usage: python scripts/bench_antibot.py [--engines a,b] [--out results.json]
Vendor engines run only when their API keys are in the environment.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import resource
import statistics
import sys
import time
from urllib.parse import urlsplit

from scrapefold import ScrapeOptions, scrape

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
    return (own + kids) // 1024  # ponytail: sum of peaks over-counts a little, fine for a bench


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engines", help="comma-separated engine override")
    ap.add_argument("--out", help="write JSON results here")
    ap.add_argument("--workers", type=int, default=WORKERS, help="parallel fetches")
    args = ap.parse_args()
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


if __name__ == "__main__":
    asyncio.run(main())
