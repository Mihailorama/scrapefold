"""Offline drift and recommendation checks for the published tool picker."""

import json
import runpy
from pathlib import Path

from enrichfold.search.engines import get_search_engine, list_search_engine_names

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "docs/tools"
DATA = json.loads((TOOLS / "engines.json").read_text())


def test_tool_picker_matches_registries() -> None:
    build = runpy.run_path(str(ROOT / "scripts/build_tool_picker.py"))
    data = DATA
    hint = "Run python scripts/build_tool_picker.py and commit the regenerated files"
    assert data == build["catalog"](), hint
    page = (TOOLS / "index.html").read_text()
    assert page == build["render"](page, data), hint
    for steps in data["ladders"].values():
        for step in steps:
            assert set(step) <= data["fetch"].keys()
    assert set(data["google"]) <= data["search"].keys()
    assert data["fetch"][data["monitor"]]["env"] == ["FIRECRAWL_API_KEY"]
    assert "scrapefold monitor list --json" in page


def test_search_comparison_matches_registry_and_costs() -> None:
    comparison = json.loads((TOOLS / "search.json").read_text())
    groups = comparison["groups"]
    for name in {*DATA["fetch"], DATA["answer"]["name"], DATA["places"]["name"]}:
        assert comparison["otherNames"][name].strip(), name
    rows = {name: row for group in groups.values() for name, row in group.items()}
    assert len(rows) == sum(map(len, groups.values()))
    assert rows.keys() == set(list_search_engine_names())
    for name, row in rows.items():
        assert row["name"].strip(), name
        if row["entry"] is not None:
            assert 0 <= row["lowest"] <= row["entry"], name
        assert row["sources"] and row["results"] and row["strength"] and row["limit"]
        estimate = get_search_engine(name).ESTIMATED_COST_USD
        if estimate is not None:
            assert estimate == row["entry"] / 1000, name
    prices = [groups["Google"][name]["entry"] for name in DATA["google"]]
    assert prices == sorted(prices)


def test_picks_follow_route_and_budget() -> None:
    data = DATA
    for route, budgets in data["picks"].items():
        ladder = [name for step in data["ladders"][route] for name in step]
        assert budgets.keys() == {"keyless", "tier", "paid"}
        for budget, pick in budgets.items():
            search, fetch = pick["search"], pick["fetch"]
            assert 3 <= len({search, *fetch}) == 1 + len(fetch) <= 5
            assert search in data["search"]
            assert fetch == sorted(fetch, key=ladder.index)
            engines = [data["fetch"][name] for name in fetch]
            if budget != "paid":
                assert not data["search"][search]["requires_api_key"]
                assert all(engine["free_tier"] for engine in engines)
            assert any(engine["requires_api_key"] for engine in engines) == (budget != "keyless")
            assert any(not engine["requires_api_key"] for engine in engines)


def test_picks_match_specialist_routes() -> None:
    picks = DATA["picks"]
    assert picks["reddit"]["paid"]["search"] == "reddit"
    assert picks["reddit"]["keyless"]["search"] == "duckduckgo"
    assert picks["reddit"]["tier"]["fetch"][0] == "lurkapi"
    assert picks["geofenced"]["keyless"]["fetch"] == [
        "requests",
        "impersonate",
        "scrapling_stealth",
    ]
    for route in ("geofenced", "classifieds"):
        assert picks[route]["paid"]["search"] == "serpapi_yandex"
        assert "oxylabs" in picks[route]["paid"]["fetch"]
        assert "oxylabs" not in picks[route]["tier"]["fetch"]
    assert picks["classifieds"]["keyless"]["fetch"][0] == "impersonate"
    assert picks["telegram"]["keyless"]["fetch"][0] == "telegram"
    assert picks["amazon_product"]["paid"]["fetch"][0] == "scrapingdog_dedicated"
    assert picks["static_general"]["paid"]["search"] == "exa"
