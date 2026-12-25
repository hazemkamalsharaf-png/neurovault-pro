"""Persistent application settings backed by a JSON file.

Every value has a sensible default, so the app works out of the box.  Values
are clamped to safe ranges both when loaded and when changed at runtime.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Callable

from . import paths

logger = logging.getLogger(__name__)

DEFAULT_ENDPOINT = "http://127.0.0.1:1234/v1"

_DEFAULTS: dict[str, Any] = {
    "llm_endpoint": DEFAULT_ENDPOINT,
    "temperature": 0.3,
    "max_tokens": 1024,
    "request_timeout": 180,
    "chat_history_limit": 50,
    "clipboard_enabled": False,  # opt-in: the history is stored unencrypted
    "llm_model": "",  # empty = whatever the server has loaded
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass
class AppSettings:
    """Application settings with JSON persistence."""

    llm_endpoint: str = _DEFAULTS["llm_endpoint"]
    temperature: float = _DEFAULTS["temperature"]
    max_tokens: int = _DEFAULTS["max_tokens"]
    request_timeout: int = _DEFAULTS["request_timeout"]
    chat_history_limit: int = _DEFAULTS["chat_history_limit"]

    # Clipboard
    clipboard_enabled: bool = _DEFAULTS["clipboard_enabled"]

    llm_model: str = _DEFAULTS["llm_model"]

    def __post_init__(self) -> None:
        self.llm_endpoint = (self.llm_endpoint or DEFAULT_ENDPOINT).strip()
        self.llm_model = (self.llm_model or "").strip()
        self.clipboard_enabled = bool(self.clipboard_enabled)
        self.temperature = _clamp(float(self.temperature), 0.0, 2.0)
        self.max_tokens = int(_clamp(int(self.max_tokens), 64, 8192))
        self.request_timeout = int(_clamp(int(self.request_timeout), 5, 600))
        self.chat_history_limit = int(
            _clamp(int(self.chat_history_limit), 1, 500)
        )

    # -- serialisation ------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppSettings":
        """Build settings from *data*, ignoring unknown or malformed keys."""
        known = {f.name for f in fields(cls)}
        kwargs: dict[str, Any] = {}
        for key, value in data.items():
            if key not in known:
                continue
            try:
                if key in ("llm_endpoint", "llm_model"):
                    kwargs[key] = str(value or "")
                elif key == "clipboard_enabled":
                    if isinstance(value, str):
                        kwargs[key] = value.strip().lower() in {"1", "true", "yes", "on"}
                    else:
                        kwargs[key] = bool(value)
                elif key == "temperature":
                    kwargs[key] = float(value)
                else:
                    kwargs[key] = int(value)
            except (TypeError, ValueError, OverflowError):
                logger.warning("Ignoring invalid setting %s=%r", key, value)
        return cls(**kwargs)


class SettingsManager:
    """Owns the live :class:`AppSettings` and notifies listeners on change."""

    def __init__(self, path: str | Path | None = None):
        self._path = Path(path) if path is not None else paths.settings_path()
        self._settings = self._load()
        self._listeners: list[Callable[[AppSettings], None]] = []

    # -- loading / saving ---------------------------------------------------

    def _load(self) -> AppSettings:
        if not self._path.exists():
            logger.info("No settings file at %s — using defaults.", self._path)
            return AppSettings()
        try:
            with open(self._path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            if not isinstance(raw, dict):
                raise ValueError("settings file does not contain an object")
            settings = AppSettings.from_dict(raw)
            logger.info("Settings loaded from %s", self._path)
            return settings
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning(
                "Failed to load settings from %s (%s) — using defaults.",
                self._path,
                exc,
            )
            return AppSettings()

    def save(self) -> None:
        """Persist the current settings next to the file they came from."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(self._settings.to_dict(), handle, indent=2)
            tmp.replace(self._path)
            logger.info("Settings saved to %s", self._path)
        except OSError as exc:
            logger.error("Could not save settings to %s: %s", self._path, exc)
            raise

    @property
    def path(self) -> Path:
        return self._path

    # -- getters ------------------------------------------------------------

    @property
    def settings(self) -> AppSettings:
        return self._settings

    def get_endpoint(self) -> str:
        return self._settings.llm_endpoint

    def get_model(self) -> str:
        return self._settings.llm_model

    def get_temperature(self) -> float:
        return self._settings.temperature

    def get_max_tokens(self) -> int:
        return self._settings.max_tokens

    def get_request_timeout(self) -> int:
        return self._settings.request_timeout

    def get_chat_history_limit(self) -> int:
        return self._settings.chat_history_limit

    def get_clipboard_enabled(self) -> bool:
        return self._settings.clipboard_enabled

    # -- setters (clamped) ---------------------------------------------------

    def set_llm_endpoint(self, value: str) -> None:
        value = (value or "").strip()
        if not value:
            raise ValueError("endpoint cannot be empty")
        self._settings.llm_endpoint = value
        self._notify()

    def set_model(self, value: str) -> None:
        self._settings.llm_model = (value or "").strip()
        self._notify()

    def set_temperature(self, value: float) -> None:
        self._settings.temperature = _clamp(float(value), 0.0, 2.0)
        self._notify()

    def set_max_tokens(self, value: int) -> None:
        self._settings.max_tokens = int(_clamp(int(value), 64, 8192))
        self._notify()

    def set_request_timeout(self, value: int) -> None:
        self._settings.request_timeout = int(_clamp(int(value), 5, 600))
        self._notify()

    def set_chat_history_limit(self, value: int) -> None:
        self._settings.chat_history_limit = int(_clamp(int(value), 1, 500))
        self._notify()

    def set_clipboard_enabled(self, value: bool) -> None:
        self._settings.clipboard_enabled = bool(value)
        self._notify()

    # -- listeners -----------------------------------------------------------

    def on_change(self, callback: Callable[[AppSettings], None]) -> None:
        self._listeners.append(callback)

    def _notify(self) -> None:
        for callback in list(self._listeners):
            try:
                callback(self._settings)
            except Exception:  # noqa: BLE001 — a bad listener must not block saves
                logger.exception("Settings listener failed")
