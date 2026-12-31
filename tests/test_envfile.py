"""SCRAPEFOLD-64: provider keys from a private env file."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scrapefold.engines.pydoll import _adapt_options
from scrapefold.engines.scrapling_stealth import _adapt
from scrapefold.envfile import headed, load_env_file
from scrapefold.options import ScrapeOptions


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


@pytest.mark.parametrize(
    ("primary_mode", "legacy_mode", "shared", "fallback"),
    [
        (0o600, 0o600, "primary", "legacy"),
        (0o610, 0o600, "legacy", "legacy"),
        (0o600, 0o602, "primary", None),
    ],
)
def test_both_env_files(tmp_path, monkeypatch, primary_mode, legacy_mode, shared, fallback):
    from enrichfold.config import load_env_file as legacy_load

    primary = _write(tmp_path, "SHARED_TEST=primary\nREAL_TEST=file", primary_mode)
    legacy = tmp_path / "legacy"
    legacy.write_text("SHARED_TEST=legacy\nFALLBACK_TEST=legacy\nREAL_TEST=legacy")
    legacy.chmod(legacy_mode)
    monkeypatch.setenv("SCRAPEFOLD_ENV_FILE", str(primary))
    monkeypatch.setenv("ENRICHFOLD_ENV_FILE", str(legacy))
    monkeypatch.setenv("REAL_TEST", "real")
    for load in (load_env_file, legacy_load):
        with monkeypatch.context() as m:
            m.setattr(os, "environ", dict(os.environ))
            load()
            assert os.getenv("REAL_TEST") == "real"
            assert os.getenv("SHARED_TEST") == shared
            assert os.getenv("FALLBACK_TEST") == fallback


@pytest.mark.parametrize(
    ("setting", "display", "platform", "expected"),
    [
        ("", ":99", "linux", False),
        ("0", ":99", "linux", False),
        ("1", "", "linux", False),
        ("1", ":99", "linux", True),
        ("1", "", "darwin", True),
    ],
)
def test_headed_needs_the_setting_and_a_display(
    monkeypatch: pytest.MonkeyPatch, setting: str, display: str, platform: str, expected: bool
) -> None:
    """SCRAPEFOLD-94: browser windows are opt-in and fall back to headless."""
    monkeypatch.setattr("scrapefold.envfile.sys.platform", platform)
    monkeypatch.setenv("SCRAPEFOLD_HEADED", setting)
    monkeypatch.setenv("DISPLAY", display)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert headed() is expected
    assert _adapt_options(ScrapeOptions(), MagicMock).headless is not expected
    assert _adapt(ScrapeOptions(), "https://example.com/").get("headless", True) is not expected
