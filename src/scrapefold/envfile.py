"""Private provider keys. Real environment, then Scrapefold, then Enrichfold."""

from pathlib import Path

from enrichfold.config import load_env_files

DEFAULT_PATH = Path("~/.config/scrapefold/env")


def load_env_file(path: str | Path | None = None) -> list[str]:
    """Load both defaults or a single explicit file and return names set."""
    return [key for status in load_env_files(path) for key in status.keys]
