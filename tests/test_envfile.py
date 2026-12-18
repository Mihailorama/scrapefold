"""SCRAPEFOLD-64: provider keys from a private env file."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scrapefold.envfile import load_env_file


def _write(tmp_path: Path, body: str, mode: int = 0o600) -> Path:
    p = tmp_path / "env"
    p.write_text(body)
    p.chmod(mode)
    return p


def test_loads_unset_keys_and_keeps_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SF_T_A", raising=False)
    monkeypatch.delenv("SF_T_B", raising=False)
    monkeypatch.setenv("SF_T_C", "from-env")
    p = _write(tmp_path, "# keys\nexport SF_T_A=one\nSF_T_B = 'two'\n\nSF_T_C=file\nnoise\n")
    assert load_env_file(p) == ["SF_T_A", "SF_T_B"]
    assert os.environ["SF_T_A"] == "one"
    assert os.environ["SF_T_B"] == "two"
    assert os.environ["SF_T_C"] == "from-env"
    monkeypatch.delenv("SF_T_A")
    monkeypatch.delenv("SF_T_B")


def test_refuses_group_readable_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SF_T_D", raising=False)
    p = _write(tmp_path, "SF_T_D=x\n", mode=0o640)
    assert load_env_file(p) == []
    assert "SF_T_D" not in os.environ
    assert "chmod 600" in capsys.readouterr().err


def test_missing_file_is_fine(tmp_path: Path) -> None:
    assert load_env_file(tmp_path / "nope") == []
