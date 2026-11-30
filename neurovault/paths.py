"""Filesystem locations used by NeuroVault Pro.

Development runs keep user data inside ``<repo>/data``.  A frozen build stores
it under ``%LOCALAPPDATA%\\NeuroVault`` instead, because the PyInstaller
``_MEIPASS`` directory is wiped on every launch and would lose the database.

``NEUROVAULT_DATA_DIR`` overrides everything (handy for tests and portable
installs).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "NeuroVault"

_REPO_ROOT = Path(__file__).resolve().parent.parent


def is_frozen() -> bool:
    """Return ``True`` when running from a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def data_dir() -> Path:
    """Directory that holds the database, settings and logs (writable)."""
    override = os.environ.get("NEUROVAULT_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if is_frozen():
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / APP_NAME
    return _REPO_ROOT / "data"


def resources_dir() -> Path:
    """Directory that holds bundled, read-only resources (assets)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", _REPO_ROOT))
    return _REPO_ROOT


def db_path() -> Path:
    return data_dir() / "neurovault.db"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def log_dir() -> Path:
    return data_dir() / "logs"


def icon_path() -> Path:
    return resources_dir() / "assets" / "icon.ico"


def ensure_dirs() -> None:
    """Create every writable directory the application needs."""
    data_dir().mkdir(parents=True, exist_ok=True)
    log_dir().mkdir(parents=True, exist_ok=True)
