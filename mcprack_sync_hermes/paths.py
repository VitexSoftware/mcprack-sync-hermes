"""Hermes Agent state paths. Hermes keeps everything under ~/.hermes, or under
$HERMES_HOME when that is set (the same variable Hermes itself honours, also
used for profiles)."""

from __future__ import annotations

import os
from pathlib import Path


def hermes_home() -> Path:
    value = os.environ.get("HERMES_HOME", "").strip()
    return Path(value).expanduser() if value else Path.home() / ".hermes"


def config_path() -> Path:
    return hermes_home() / "config.yaml"


def env_path() -> Path:
    return hermes_home() / ".env"


def skills_dir() -> Path:
    return hermes_home() / "skills"
