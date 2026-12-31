"""Host settings and private provider keys. Real environment, then Scrapefold, then Enrichfold."""

import logging
import os
import sys
from pathlib import Path
from threading import Lock

from enrichfold.config import load_env_files

DEFAULT_PATH = Path("~/.config/scrapefold/env")


def load_env_file(path: str | Path | None = None) -> list[str]:
    """Load both defaults or a single explicit file and return names set."""
    return [key for status in load_env_files(path) for key in status.keys]


_loaded_pid: int | None = None
_lock = Lock()


def ensure_env_loaded() -> None:
    """Load defaults once before constructing engines, also for library callers."""
    global _loaded_pid
    with _lock:
        if _loaded_pid != os.getpid():
            load_env_file()
            _loaded_pid = os.getpid()


def extra_engines() -> tuple[str, ...]:
    """Read host preferences after ensure_env_loaded(), preserving the requested order."""
    from scrapefold.engines import resolve_alias
    from scrapefold.ladders import FREE_BROWSERS

    names = []
    for item in os.getenv("SCRAPEFOLD_EXTRA_ENGINES", "").split(","):
        name = resolve_alias(item.strip().lower())
        if not name or name in names:
            continue
        if name not in FREE_BROWSERS:
            logging.getLogger(__name__).warning(
                "SCRAPEFOLD_EXTRA_ENGINES: ignoring %r (expected a free local browser)", name
            )
            continue
        names.append(name)
    return tuple(names)


def headed() -> bool:
    """True when the host asked for browser windows and has a display to draw them on."""
    if os.getenv("SCRAPEFOLD_HEADED", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return False
    if sys.platform in {"darwin", "win32"} or os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"):
        return True
    logging.getLogger(__name__).warning(
        "SCRAPEFOLD_HEADED: no display, running headless (start under xvfb-run)"
    )
    return False
