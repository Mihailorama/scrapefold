"""Private provider keys. Real environment, then Scrapefold, then Enrichfold."""

import os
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
