"""Provider keys from an env file, so agents never call a vault per query (ENRICHFOLD-34).

``load_env_file()`` reads ``KEY=VALUE`` lines from ``$ENRICHFOLD_ENV_FILE`` or
``~/.config/enrichfold/env`` into ``os.environ``. Variables already set in the
environment win. The file is refused (not read) when its group or others have
any permission bit, so a key file never leaks through a loose ``chmod``.
"""

from __future__ import annotations

import os
import stat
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


def load_env_file(path: str | os.PathLike[str] | None = None) -> EnvFileStatus:
    file = Path(path).expanduser() if path else env_file_path()
    try:
        mode = file.stat().st_mode
    except FileNotFoundError:
        return EnvFileStatus(str(file), "missing")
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
        if name.isidentifier() and name not in os.environ:
            os.environ[name] = value
            keys.append(name)
    return EnvFileStatus(str(file), "loaded", tuple(keys))


__all__ = ["DEFAULT_ENV_FILE", "EnvFileStatus", "env_file_path", "load_env_file"]
