"""Rebuild the /tools/ catalog and static SEO snippets (SCRAPEFOLD-70)."""

import inspect
import json
import re
from html import escape
from pathlib import Path

from enrichfold.search import PerplexityAnswerEngine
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
    return {
        "fetch": fetch,
        "search": search,
        "examples": {task: {"url": url, "route": classify_url(url)} for task, url in URLS.items()},
        "ladders": {
            name: [list(step_engines(s)) for s in steps] for name, steps in LADDERS.items()
        },
        "google": list(GOOGLE_ORDER),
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


NOTES = {
    "Page to Markdown": "Already have the URL? Start with a keyless HTTP request. The router can try browsers if the page needs JavaScript.",
    "Protected site": "Exa can fetch a URL, but a challenge can call for a different browser or provider. Select the detected protection to see the follow-up route.",
    "Web search": "Use Exa alone for a single source. Combine it with Tavily to merge rankings, or use DuckDuckGo without a key.",
    "Answer with citations": "Use Exa for individual hits. This command returns a written answer with its source links.",
    "Reddit": "Search Reddit directly for threads and their top comments without an API key. Use the fetch ladder for a known URL.",
    "LinkedIn": "The public profile reader checks structured data first. Exa is one of the later options. Keenable needs a key on LinkedIn.",
    "Maps and places": "A web result can mention a café anywhere. This query limits places to a radius around coordinates.",
    "Russian sites": "Fetch the known article URL directly. This example uses the general route today. A dedicated Russian route is coming.",
    "Classifieds": "Fetch the listing URL directly to inspect its current contents. A dedicated Russian classifieds route is coming.",
    "Social stats": "Use a profile URL to try social APIs that can return structured counts. The fields depend on the provider.",
}


def table(kind: str, engines: dict) -> str:
    labels = {
        "js_rendering": "JavaScript",
        "stealth": "Stealth",
        "screenshot": "Screenshot",
        "crawl_native": "Native crawl",
        "output_native_markdown": "Native Markdown",
        "site_classified": "Site-specific",
    }
    headings = ["Engine", "Key required"]
    if kind == "fetch":
        headings.extend(["Free tier", "Capabilities"])
    headings.append("Credential variables")
    rows = []
    flags = {True: "Yes", False: "No", None: "—"}
    for name, info in sorted(engines.items()):
        cells = [name, flags[info["requires_api_key"]]]
        if kind == "fetch":
            cells.extend(
                [flags[info["free_tier"]], ", ".join(labels[c] for c in info["capabilities"])]
            )
        cells.append(", ".join(info["env"]))
        rows.append("<tr>" + " ".join(f"<td>{escape(v or '—')}</td>" for v in cells) + "</tr>")
    head = "".join(f"<th><button>{label}</button></th>" for label in headings)
    return "\n".join(
        [
            f'<table aria-labelledby="{kind}"><thead><tr>{head}</tr></thead><tbody>',
            *rows,
            f'</tbody><tfoot hidden><tr><td colspan="{len(headings)}">No matching engines</td></tr></tfoot></table>',
        ]
    )


def ladder(steps: list, engines: dict, task: str) -> str:
    rows = []
    for group in steps:
        tags = []
        for name in group:
            info = engines[name]
            keyed = info["requires_api_key"] or (task == "LinkedIn" and name == "keenable")
            label = "◆ " if keyed else "○ "
            tier = '<span class="free"> ✓</span>' if info.get("free_tier") else ""
            env = escape(", ".join(info["env"]))
            tags.append(
                f'<code class="{"key" if keyed else "free"}" title="{env}">{label}{escape(name)}{tier}</code>'
            )
        rows.append("<li>" + "".join(tags) + "</li>")
    return "<ol>" + "\n".join(rows) + "</ol>"


def picker(data: dict) -> str:
    buttons = "".join(f"<button>{task}</button>" for task in NOTES)
    parts = [
        f'<div class="picker"><div id="tasks" role="group" aria-label="Task" hidden>{buttons}</div><section id="result" aria-live="polite">'
    ]
    for task, note in NOTES.items():
        parts.append(
            f'<article><div class="row"><h3>{task}</h3><button class="copy" hidden>Copy command</button></div>'
        )
        example = data["examples"].get(task)
        if example or task == "Protected site":
            command = "scrapefold scrape " + (example["url"] if example else '"$URL"')
            if task == "Social stats":
                command += " --json"
            if task == "Reddit":
                command += '\nscrapefold search "asyncio" --engine reddit --subreddit Python,learnpython --json'
            if example:
                route = example["route"]
                if route == "geofenced":
                    note = "Set SCRAPEFOLD_RU_PROXY for a Russian exit. The geo route also supports configured Oxylabs and Bright Data accounts."
                elif route == "classifieds":
                    command = "scrapefold classifieds https://www.avito.ru/moskva/kvartiry/prodam --pages 2 --json"
                    note = "Extract item cards from listing pages. Set SCRAPEFOLD_RU_PROXY for a Russian exit."
                steps = (
                    "<strong>Fetch ladder · "
                    + escape(route.replace("_", " "))
                    + "</strong>"
                    + ladder(data["ladders"][route], data["fetch"], task)
                )
            else:
                vendors = ["Cloudflare", "DataDome", "Akamai", "PerimeterX"]
                steps = (
                    '<select id="vendor" aria-label="Detected protection">'
                    + "".join(f"<option>{v}</option>" for v in vendors)
                    + "</select>"
                )
                for v in vendors:
                    steps += (
                        f'<div class="vendor">{v}'
                        + ladder(data["ladders"][v.lower() + "_protected"], data["fetch"], task)
                        + "</div>"
                    )
            detail = (
                ("Set URL to the target page. " if not example else "")
                + "Engines on one line belong to the same step. The router stops on a usable result and can skip steps based on access, policy or budget."
            )
        elif task == "Web search":
            command = 'scrapefold search "python async" --engines exa,tavily --json'
            steps = "Parallel search · merged results" + ladder(
                [["exa", "tavily"]], data["search"], task
            )
            detail = (
                "For Google results, replace exa,tavily with google. Configured providers run in order until one succeeds: "
                + " → ".join(data["google"])
                + "."
            )
        else:
            answer = task == "Answer with citations"
            provider = data["answer" if answer else "places"]
            name = provider["name"]
            command = (
                f'scrapefold ask "Who created Python?" --engine {name} --json'
                if answer
                else f'scrapefold places "cafe" --lat 52.52 --lng 13.405 --radius-m 500 --provider {name} --max-requests 1 --json'
            )
            steps = "Single provider · no fallback" + ladder(
                [[name]], {name: dict(provider, requires_api_key=True)}, task
            )
            detail = "Set " + " or ".join(provider["env"]) + "."
        parts.append(
            f'<pre>{escape(command, quote=False)}</pre><div class="legend">○ No key · ✓ Free tier · ◆ Key required</div>{steps}<p>{escape(detail)}</p><p class="why"><strong>Why not just Exa? </strong>{escape(note)}</p></article>'
        )
    return "\n".join([*parts, "</section></div>"])


def render(page: str, data: dict) -> str:
    fetch, search = data["fetch"], data["search"]
    description = (
        f"Pick the right tool for each job from {len(fetch)} fetch engines and {len(search)} search APIs "
        "in Scrapefold: protected sites, web search, Reddit, LinkedIn, maps and Russian sites. "
        "Firecrawl, Exa, Tavily and more, compared."
    )
    markdown = ", ".join(
        n
        for n, info in fetch.items()
        if not info["requires_api_key"] and "output_native_markdown" in info["capabilities"]
    )
    crawlers = ", ".join(
        n
        for n, info in fetch.items()
        if n != "firecrawl" and "crawl_native" in info["capabilities"]
    )
    keyless = ", ".join(n for n, info in search.items() if not info["requires_api_key"])
    reddit = data["examples"]["Reddit"]
    first = data["ladders"][reddit["route"]][0]
    mcp = data["mcp"]
    faq = [
        (
            "Firecrawl alternatives",
            "What are the best Firecrawl alternatives?",
            f"For native Markdown without an API key, try {markdown}."
            + (f" For native crawling, try {crawlers}." if crawlers else ""),
        ),
        (
            "Exa vs Tavily, and when you need neither",
            "Exa vs Tavily: which one?",
            f"Exa handles both URL fetches and search with {search['exa']['env'][0]}. Tavily is a search engine here and uses {search['tavily']['env'][0]}. For keyless search, try {keyless}.",
        ),
        (
            "Best SERP API for agents",
            "Which SERP API is best for AI agents?",
            f"For Google results with fallback, choose google. It tries configured providers in this order: {', '.join(data['google'])}.",
        ),
        (
            "Web search MCP",
            "Is there a web search MCP server that combines several engines?",
            f"Yes. Install {mcp['extra']} and start {mcp['command']}. Pass exa,tavily as the {mcp['parameter']} parameter of the {mcp['tool']} tool to combine both.",
        ),
        (
            "Reddit",
            "How do I scrape Reddit?",
            f"Run scrapefold scrape {reddit['url']} to fetch a subreddit. The first step can use these engines: {', '.join(first)}.",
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
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for _, q, a in faq
        ],
    }
    answers = "\n".join(
        f"<h2>{escape(h)}</h2>\n<h3>{escape(q)}</h3>\n<p>{escape(a)}</p>" for h, q, a in faq
    )
    answers += f'\n<script type="application/ld+json">{json.dumps(schema, indent=2)}</script>'
    for marker, content in (
        ("meta", meta),
        ("faq", answers),
        ("picker", picker(data)),
        ("fetch", table("fetch", fetch)),
        ("search", table("search", search)),
    ):
        start, end = f"<!-- generated {marker} -->", f"<!-- end {marker} -->"
        page = page[: page.index(start)] + f"{start}\n{content}\n" + page[page.index(end) :]
    return page


if __name__ == "__main__":
    data = catalog()
    index = TOOLS / "index.html"
    index.write_text(render(index.read_text(), data))
    (TOOLS / "engines.json").write_text(json.dumps(data, indent=2) + "\n")
