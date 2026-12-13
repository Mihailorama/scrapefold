"""Load provider keys from a private env file (SCRAPEFOLD-64).

Default path ``~/.config/scrapefold/env``, override with ``SCRAPEFOLD_ENV_FILE``.
``KEY=VALUE`` lines; ``#`` comments, blank lines and a leading ``export`` are allowed.
Variables already set in the environment win. A file readable by group or others
is refused with a warning, since it holds API keys.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

DEFAULT_PATH = Path("~/.config/scrapefold/env")


def load_env_file(path: str | Path | None = None) -> list[str]:
    """Set unset variables from the env file and return the names loaded."""
    p = Path(path or os.environ.get("SCRAPEFOLD_ENV_FILE") or DEFAULT_PATH).expanduser()
    if not p.is_file():
        return []
    if p.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(
            f"scrapefold: ignoring {p}: readable by group or others, run `chmod 600 {p}`",
            file=sys.stderr,
        )
        return []
    loaded = []
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded
