"""Offline drift check for the published tool picker."""

import json
import runpy
from pathlib import Path


def test_tool_picker_matches_registries() -> None:
    root = Path(__file__).resolve().parents[1]
    build = runpy.run_path(str(root / "scripts/build_tool_picker.py"))
    tools = root / "docs/tools"
    data = json.loads((tools / "engines.json").read_text())
    hint = "Run python scripts/build_tool_picker.py and commit the regenerated files"
    assert data == build["catalog"](), hint
    page = (tools / "index.html").read_text()
    assert page == build["render"](page, data), hint
    for steps in data["ladders"].values():
        for step in steps:
            assert set(step) <= data["fetch"].keys()
    assert set(data["google"]) <= data["search"].keys()


def test_static_picker() -> None:
    docs = Path(__file__).resolve().parents[1] / "docs"
    page = (docs / "tools/index.html").read_text()
    for html in (page, (docs / "index.html").read_text()):
        assert "--engine reddit --subreddit" in html
        for cmd in ("search", "ask", "places"):
            assert f"enrichfold {cmd}" not in html
            assert f"scrapefold {cmd}" in html
    assert "Loading engines" not in page
    assert "<td>duckduckgo</td>" in page and "<td>firecrawl</td>" in page
    assert (
        "firecrawl"
        not in page.split("What are the best Firecrawl alternatives?</h3>")[1]
        .split("</p>")[0]
        .lower()
    )


def test_picker_uses_classifieds_command_when_registered() -> None:
    root = Path(__file__).resolve().parents[1]
    build = runpy.run_path(str(root / "scripts/build_tool_picker.py"))
    data = build["catalog"]()
    for task, route in (("Classifieds", "classifieds"), ("Russian sites", "geofenced")):
        data["examples"][task]["route"] = route
        data["ladders"][route] = [["impersonate"]]
    picker = build["picker"](data)
    assert "scrapefold classifieds " in picker
    assert "route is coming" not in picker
