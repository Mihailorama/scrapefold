import pytest


@pytest.fixture(autouse=True)
def _no_user_env_file(monkeypatch, tmp_path):
    """Never read the developer's real ~/.config/enrichfold/env in tests."""
    monkeypatch.setenv("ENRICHFOLD_ENV_FILE", str(tmp_path / "absent.env"))
