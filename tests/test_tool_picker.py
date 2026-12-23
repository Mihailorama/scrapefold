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
    assert data["fetch"][data["monitor"]]["env"] == ["FIRECRAWL_API_KEY"]
    assert "scrapefold monitor list --json" in page
