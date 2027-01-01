"""Hermes Agent state paths. Hermes keeps everything under ~/.hermes (on Windows
%LOCALAPPDATA%\\hermes), or under $HERMES_HOME when that is set (the same
variable Hermes itself honours, also used for profiles)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def hermes_home() -> Path:
    value = os.environ.get("HERMES_HOME", "").strip()
    if value:
        return Path(value).expanduser()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "hermes"
    return Path.home() / ".hermes"


def config_path() -> Path:
    return hermes_home() / "config.yaml"


def env_path() -> Path:
    return hermes_home() / ".env"


def skills_dir() -> Path:
    return hermes_home() / "skills"
