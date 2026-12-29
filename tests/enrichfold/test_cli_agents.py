import json
import os

import pytest
from typer.testing import CliRunner

from enrichfold import cli
from enrichfold.config import load_env_file
from enrichfold.search import AnswerResult, Citation, SearchEngine, SearchEngineError, SearchHit
from enrichfold.search.engines.exa_search import ExaSearchEngine
from scrapefold.cli import app


def test_env_file_loads_and_environment_wins(tmp_path, monkeypatch):
    f = tmp_path / "env"
    f.write_text("# keys\nexport EXA_API_KEY='from-file'\nTAVILY_API_KEY=t\nbad line\n")
    f.chmod(0o600)
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    monkeypatch.setenv("TAVILY_API_KEY", "from-env")
    status = load_env_file(f)
    assert status.state == "loaded" and status.keys == ("EXA_API_KEY",)
    assert os.environ["EXA_API_KEY"] == "from-file"
    assert os.environ["TAVILY_API_KEY"] == "from-env"
    monkeypatch.delenv("EXA_API_KEY")


def test_env_file_refused_when_group_readable(tmp_path, monkeypatch):
    f = tmp_path / "env"
    f.write_text("EXA_API_KEY=x\n")
    f.chmod(0o640)
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    status = load_env_file(f)
    assert status.state == "refused" and "chmod 600" in status.reason
    assert "EXA_API_KEY" not in os.environ
    assert load_env_file(tmp_path / "nope").state == "missing"


def test_search_json_schema(monkeypatch, capsys):
    async def fake_search(self, query, opts):
        if self.NAME == "serper":
            raise SearchEngineError(self.NAME, "HTTP 403 api_key=sentinel")
        return [SearchHit(url="https://a.com", title="A", snippet="s", engine=self.NAME)]

    monkeypatch.setattr(SearchEngine, "search", fake_search)
    ticks = iter([0, 0.125, 0.125, 0.375, 0.375, 0.875] * 2)
    monkeypatch.setattr("enrichfold.search.api.monotonic", ticks.__next__)
    args = ["search", "q", "--engines", "exa,tavily,serper", "--json"]
    with pytest.raises(SystemExit) as exit_:
        cli.main(args)
    assert exit_.value.code == 0
    output = capsys.readouterr().out
    new = CliRunner().invoke(app, args)
    assert new.exit_code == 0 and new.stdout == output
    assert json.loads(output) == {
        "query": "q",
        "results": [
            {
                "engine": "exa",
                "engines": ["exa", "tavily"],
                "title": "A",
                "url": "https://a.com",
                "snippet": "s",
                "score": round(2 / 61, 6),
            }
        ],
        "engines": [
            {
                "engine": "exa",
                "ms": 125,
                "ok": True,
                "error": None,
                "cost_units": ExaSearchEngine.ESTIMATED_COST_USD,
                "results": 1,
            },
            {
                "engine": "tavily",
                "ms": 250,
                "ok": True,
                "error": None,
                "cost_units": None,
                "results": 1,
            },
            {
                "engine": "serper",
                "ms": 500,
                "ok": False,
                "error": "[serper] HTTP 403 api_key=[redacted]",
                "cost_units": None,
                "results": 0,
            },
        ],
    }


def test_search_json_error(monkeypatch, capsys):
    async def failing(self, query, opts):
        raise SearchEngineError(self.NAME, "failed")

    monkeypatch.setattr(SearchEngine, "search", failing)
    args = ["search", "q", "--engines", "exa", "--json"]
    with pytest.raises(SystemExit) as exit_:
        cli.main(args)
    assert exit_.value.code == 1
    error = capsys.readouterr().out
    assert list(json.loads(error)) == ["error"]
    assert "all search engines failed" in json.loads(error)["error"]
    new = CliRunner().invoke(app, args)
    assert new.exit_code == 1 and new.stdout == error


def test_ask_json_schema_and_default_model(monkeypatch, capsys):
    from enrichfold.search import PerplexityAnswerEngine

    seen = {}

    async def fake_answer(self, query):
        seen["model"] = self.model
        return AnswerResult(
            "Paris.", (Citation("https://x.fr", "X", "snip"),), "perplexity", self.model
        )

    monkeypatch.setenv("PERPLEXITY_API_KEY", "k")
    monkeypatch.setattr(PerplexityAnswerEngine, "answer", fake_answer)
    with pytest.raises(SystemExit):
        cli.main(["ask", "capital of France?", "--json"])
    assert seen["model"] == "sonar"
    output = capsys.readouterr().out
    new = CliRunner().invoke(app, ["ask", "capital of France?", "--json"])
    assert new.exit_code == 0 and new.stdout == output
    assert json.loads(output) == {
        "engine": "perplexity",
        "model": "sonar",
        "answer": "Paris.",
        "citations": [{"url": "https://x.fr", "title": "X", "snippet": "snip"}],
    }


def test_ask_openai_defaults_model_and_needs_key(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("SCRAPEFOLD_ENV_FILE", "/nonexistent")
    monkeypatch.setenv("ENRICHFOLD_ENV_FILE", "/nonexistent")
    with pytest.raises(SystemExit) as exit_:
        cli.main(["ask", "q", "--engine", "openai", "--json"])
    assert exit_.value.code == 1
    assert "OPENAI_API_KEY" in json.loads(capsys.readouterr().out)["error"]
