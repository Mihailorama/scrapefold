"""Rebuild the /tools/ catalog and static SEO snippets (SCRAPEFOLD-70)."""

import inspect
import json
import re
from html import escape
from pathlib import Path

from enrichfold.search import PerplexityAnswerEngine
from enrichfold.search.api import _NOT_DEFAULT
from enrichfold.search.engines.google_search import GOOGLE_ORDER
from enrichfold.search.places import PROVIDERS
from scrapefold.engines import get_engine, list_engine_names
from scrapefold.ladders import LADDERS, classify_url, step_engines
from scrapefold.search import get_search_engine, list_search_engine_names

TOOLS = Path(__file__).resolve().parents[1] / "docs/tools"
URLS = {
    "Page to Markdown": "https://example.com/",
    "Reddit": "https://www.reddit.com/r/python/",
    "LinkedIn": "https://www.linkedin.com/in/john-doe/",
    "Russian sites": "https://www.kommersant.ru/",
    "Classifieds": "https://www.avito.ru/",
    "Social stats": "https://www.instagram.com/nasa/",
}


# ENRICHFOLD-38. Search engines do not declare free tiers. Use the keyless
# search fallback unless the visitor explicitly allows paid calls.
PAID_SEARCH = {
    "static_general": "exa",
    "geofenced": "serpapi_yandex",
    "reddit": "reddit",
    "telegram": "google",
    "amazon_product": "google",
    "classifieds": "serpapi_yandex",
}


def shortlist(route: str, budget: str, ladders: dict, fetch: dict) -> dict:
    eligible = [
        name
        for step in ladders[route]
        for name in step
        if budget == "paid"
        or (budget == "tier" and fetch[name]["free_tier"])
        or (budget == "keyless" and not fetch[name]["requires_api_key"])
    ]
    # Keep ladder order and reserve a place for a different access option
    # when the first two engines both require keys or both run without one.
    selected = eligible[:3]
    if len(selected) == 3 and len({fetch[n]["requires_api_key"] for n in selected}) == 1:
        for name in eligible[3:]:
            if fetch[name]["requires_api_key"] != fetch[selected[0]]["requires_api_key"]:
                selected[-1] = name
                break
    return {
        "search": PAID_SEARCH[route] if budget == "paid" else "duckduckgo",
        "fetch": selected,
    }


def key_names(engine: type) -> list[str]:
    # Read source only. Never instantiate engines or put environment values in the site.
    if key := getattr(engine, "API_KEY_ENV", None):
        return [key]
    source = inspect.getsource(inspect.getattr_static(engine, "__init__"))
    names = re.findall(r"""os\.(?:getenv\(|environ(?:\.get\(|\[))\s*["']([A-Z0-9_]+)["']""", source)
    return [
        n
        for n in names
        if n.endswith(
            (
                "_KEY",
                "_TOKEN",
                "_LOGIN",
                "_PASSWORD",
                "_USERNAME",
                "_CLIENT_ID",
                "_CLIENT_SECRET",
                "_ACCOUNT_ID",
                "_ZONE",
            )
        )
    ]


def catalog() -> dict:
    fetch = {}
    for name in list_engine_names():
        engine = get_engine(name)
        caps = engine.CAPABILITIES
        fetch[name] = {
            "requires_api_key": caps.requires_api_key,
            "env": key_names(engine),
            "free_tier": caps.free_tier,
            "capabilities": [
                flag
                for flag in (
                    "js_rendering",
                    "stealth",
                    "screenshot",
                    "crawl_native",
                    "output_native_markdown",
                    "site_classified",
                )
                if getattr(caps, flag)
            ],
        }
    search = {}
    for name in list_search_engine_names():
        provider = get_search_engine(name)
        search[name] = {"requires_api_key": provider.REQUIRES_API_KEY, "env": key_names(provider)}
    ladders = {name: [list(step_engines(s)) for s in steps] for name, steps in LADDERS.items()}
    return {
        "fetch": fetch,
        "search": search,
        "examples": {task: {"url": url, "route": classify_url(url)} for task, url in URLS.items()},
        "ladders": ladders,
        "picks": {
            route: {
                budget: shortlist(route, budget, ladders, fetch)
                for budget in ("keyless", "tier", "paid")
            }
            for route in PAID_SEARCH
        },
        "google": list(GOOGLE_ORDER),
        "named_only": sorted(_NOT_DEFAULT),
        "monitor": get_engine("firecrawl").NAME,
        "answer": {
            "name": PerplexityAnswerEngine.NAME,
            "env": list(PerplexityAnswerEngine.KEY_ENV),
        },
        "places": {"name": "scrapingdog", "env": list(PROVIDERS["scrapingdog"][-1])},
        "mcp": {
            "command": "scrapefold mcp",
            "extra": "scrapefold[mcp]",
            "tool": "search",
            "parameter": "engines",
        },
    }


def render(page: str, data: dict) -> str:
    fetch, search = data["fetch"], data["search"]
    description = (
        f"Pick the right tool for each job from {len(fetch)} fetch engines and {len(search)} search APIs "
        "in Scrapefold for protected sites, web search, Reddit, LinkedIn, maps and Russian sites. "
        "Compare search sources, prices and free allowances."
    )
    comparison = json.loads((TOOLS / "search.json").read_text())
    products = comparison["otherNames"]
    engines = {k: v["name"] for group in comparison["groups"].values() for k, v in group.items()}

    def label(name: str, names: dict) -> str:
        return f"{names[name]} (`{name}`)"

    markdown = ", ".join(
        label(n, products)
        for n, info in fetch.items()
        if not info["requires_api_key"] and "output_native_markdown" in info["capabilities"]
    )
    crawlers = ", ".join(
        label(n, products) for n, info in fetch.items() if "crawl_native" in info["capabilities"]
    )
    keyless = ", ".join(
        label(n, engines) for n, info in search.items() if not info["requires_api_key"]
    )
    reddit = data["examples"]["Reddit"]
    first = data["ladders"][reddit["route"]][0]
    mcp = data["mcp"]
    faq = [
        (
            "Firecrawl alternatives",
            "Which engines return Markdown without a key?",
            f"For native Markdown without an API key, try {markdown}. For a native crawl endpoint, the registry lists {crawlers}.",
        ),
        (
            "Web search without a key",
            "What runs without API keys?",
            f"Run `scrapefold search` with a query to use {keyless}. For the shared public quota at {engines['keenable']}, add `--engines keenable`.",
        ),
        (
            "Google, Yandex and Bing",
            "Which provider returns the results?",
            f"Google tries configured providers in order, starting with {label(data['google'][0], engines)}. "
            f"{label('outscraper', engines)} runs separately. Choose {label('serpapi_yandex', engines)} "
            f"or {label('serpapi_bing', engines)} for other indexes.",
        ),
        (
            "Web search MCP",
            "How do I combine search engines?",
            f"Install {mcp['extra']} and start {mcp['command']}. Leave {mcp['parameter']} unset for the default {mcp['tool']} or pass a comma-separated list. For DuckDuckGo and Google, use `duckduckgo,google`.",
        ),
        (
            "Reddit",
            "How do I scrape Reddit?",
            f"Run `scrapefold scrape {reddit['url']}` to fetch a subreddit. The first step races available engines from this group: {', '.join(label(n, products) for n in first)}.",
        ),
    ]
    title = page.split("<title>")[1].split("</title>")[0]
    meta = f"""<meta name="description" content="{description}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">"""
    schema = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": q,
                "acceptedAnswer": {"@type": "Answer", "text": a.replace("`", "")},
            }
            for _, q, a in faq
        ],
    }

    def format_answer(answer: str) -> str:
        return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(answer))

    answers = "\n".join(
        f"<h2>{escape(h)}</h2>\n<h3>{escape(q)}</h3>\n<p>{format_answer(a)}</p>" for h, q, a in faq
    )
    answers += f'\n<script type="application/ld+json">{json.dumps(schema, indent=2)}</script>'
    for marker, content in (("meta", meta), ("faq", answers)):
        start, end = f"<!-- generated {marker} -->", f"<!-- end {marker} -->"
        page = page[: page.index(start)] + f"{start}\n{content}\n" + page[page.index(end) :]
    return page


if __name__ == "__main__":
    data = catalog()
    index = TOOLS / "index.html"
    index.write_text(render(index.read_text(), data))
    (TOOLS / "engines.json").write_text(json.dumps(data, indent=2) + "\n")
