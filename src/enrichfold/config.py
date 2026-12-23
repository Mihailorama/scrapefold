"""Load private Scrapefold settings with legacy Enrichfold fallback (SCRAPEFOLD-67)."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import MutableMapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ENV_FILE = "~/.config/enrichfold/env"


@dataclass(frozen=True)
class EnvFileStatus:
    path: str
    state: str
    """loaded, missing or refused"""
    keys: tuple[str, ...] = ()
    """Names (never values) of the variables the file set."""
    reason: str = ""


def env_file_path() -> Path:
    return Path(os.environ.get("ENRICHFOLD_ENV_FILE") or DEFAULT_ENV_FILE).expanduser()


def _read_file(path: str | os.PathLike[str], dest: MutableMapping[str, str]) -> EnvFileStatus:
    file = Path(path).expanduser()
    try:
        mode = file.stat().st_mode
    except FileNotFoundError:
        return EnvFileStatus(str(file), "missing")
    if not stat.S_ISREG(mode):
        return EnvFileStatus(str(file), "refused", reason="not a regular file")
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        return EnvFileStatus(
            str(file),
            "refused",
            reason=f"mode {stat.S_IMODE(mode):o}; run chmod 600 {file}",
        )
    keys = []
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.removeprefix("export ").partition("=")
        name, value = name.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if name.isidentifier() and name not in dest:
            dest[name] = value
            keys.append(name)
    return EnvFileStatus(str(file), "loaded", tuple(keys))


def _paths() -> list[Path]:
    primary = os.environ.get("SCRAPEFOLD_ENV_FILE") or "~/.config/scrapefold/env"
    return list(dict.fromkeys([Path(primary).expanduser(), env_file_path()]))


def setting(name: str) -> str:
    """Resolve one setting without exporting file credentials."""
    if name in os.environ:
        return os.environ[name]
    settings: dict[str, str] = {}
    for path in _paths():
        _read_file(path, settings)
        if name in settings:
            return settings[name]
    return ""


def load_env_files(path: str | os.PathLike[str] | None = None) -> list[EnvFileStatus]:
    """Resolve paths before reading either file. First value wins for each key."""
    paths = [Path(path)] if path is not None else _paths()
    statuses = [_read_file(file, os.environ) for file in paths]
    for status in statuses:
        if status.state == "refused":
            print(f"ignoring {status.path}: {status.reason}", file=sys.stderr)
    return statuses


def load_env_file(path: str | os.PathLike[str] | None = None) -> EnvFileStatus:
    """Load both defaults and preserve the legacy status for Enrichfold callers."""
    return load_env_files(path)[-1]


__all__ = ["DEFAULT_ENV_FILE", "EnvFileStatus", "env_file_path", "load_env_file"]
