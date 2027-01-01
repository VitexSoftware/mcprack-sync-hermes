"""Where the client keeps its files, Windows included."""

from pathlib import Path

import pytest

from mcprack_sync_hermes import  paths


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for name in ("HERMES_HOME", "CLINE_DIR", "CODEX_HOME", "VIBE_HOME", "XDG_CONFIG_HOME",
                 "OMP_PROFILE", "PI_PROFILE", "PI_CONFIG_DIR", "PI_CODING_AGENT_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    return tmp_path


def test_hermes_home(home, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "win32")
    assert paths.hermes_home() == home / "Local" / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home / "own"))
    assert paths.hermes_home() == home / "own"
