"""Clipboard capture for Windows.

Tk's clipboard API must only be touched from the thread that created the
interpreter, so the watcher talks to the Win32 clipboard API through ctypes
instead.  Reading is cheap: the sequence number changes only when the
clipboard owner actually writes something new.
"""

from __future__ import annotations

import ctypes
import logging
import os
import threading
import time
from ctypes import wintypes
from typing import Callable, Optional, Protocol

logger = logging.getLogger(__name__)

CF_UNICODETEXT = 13
DEFAULT_POLL_SECONDS = 0.6
MAX_CLIP_CHARS = 100_000
OPEN_ATTEMPTS = 5
OPEN_RETRY_DELAY = 0.02


class ClipboardReader(Protocol):
    """Minimal interface the watcher needs (lets tests inject a fake)."""

    def sequence(self) -> int:
        ...

    def read_text(self) -> Optional[str]:
        ...


# ---------------------------------------------------------------------------
# Win32 implementation
# ---------------------------------------------------------------------------


class _Win32Clipboard:
    """Reads Unicode text from the Windows clipboard."""

    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        self._user32.OpenClipboard.argtypes = [wintypes.HWND]
        self._user32.OpenClipboard.restype = wintypes.BOOL
        self._user32.CloseClipboard.argtypes = []
        self._user32.CloseClipboard.restype = wintypes.BOOL
        self._user32.GetClipboardData.argtypes = [wintypes.UINT]
        self._user32.GetClipboardData.restype = wintypes.HANDLE
        self._user32.GetClipboardSequenceNumber.argtypes = []
        self._user32.GetClipboardSequenceNumber.restype = wintypes.DWORD

        self._kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
        self._kernel32.GlobalLock.restype = ctypes.c_void_p
        self._kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
        self._kernel32.GlobalUnlock.restype = wintypes.BOOL

    def sequence(self) -> int:
        return int(self._user32.GetClipboardSequenceNumber())

    def read_text(self) -> Optional[str]:
        for _ in range(OPEN_ATTEMPTS):
            if self._user32.OpenClipboard(None):
                break
            time.sleep(OPEN_RETRY_DELAY)
        else:
            return None

        try:
            handle = self._user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return None
            pointer = self._kernel32.GlobalLock(handle)
            if not pointer:
                return None
            try:
                return ctypes.wstring_at(pointer)
            finally:
                self._kernel32.GlobalUnlock(handle)
        except OSError:  # pragma: no cover — clipboard was re-owned mid-read
            logger.debug("Clipboard read failed", exc_info=True)
            return None
        finally:
            self._user32.CloseClipboard()


def win32_clipboard() -> Optional[ClipboardReader]:
    """Return a reader, or ``None`` when the platform has no Win32 clipboard."""
    if os.name != "nt":
        return None
    try:
        return _Win32Clipboard()
    except OSError:  # pragma: no cover — user32 missing
        logger.warning("Win32 clipboard unavailable", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# Watcher thread
# ---------------------------------------------------------------------------


class ClipboardWatcher(threading.Thread):
    """Polls for new clipboard text and hands it to ``on_text``.

    ``on_text`` runs on this thread, so the UI must marshal it back onto the
    main loop (``UiDispatcher``).
    """

    def __init__(
        self,
        on_text: Callable[[str], None],
        reader: Optional[ClipboardReader] = None,
        poll_interval: float = DEFAULT_POLL_SECONDS,
        max_chars: int = MAX_CLIP_CHARS,
    ):
        super().__init__(name="ClipboardWatcher", daemon=True)
        self._on_text = on_text
        self._reader = reader if reader is not None else win32_clipboard()
        self._poll = max(0.05, float(poll_interval))
        self._max_chars = max_chars
        self._stop_event = threading.Event()
        self._last_sequence = -1
        self._last_text = ""
        if self._reader is not None:
            try:
                self._last_sequence = self._reader.sequence()
            except Exception:  # noqa: BLE001 — clipboard may be locked at boot
                logger.debug("Could not read initial clipboard sequence", exc_info=True)

    @property
    def available(self) -> bool:
        return self._reader is not None

    def run(self) -> None:
        reader = self._reader
        if reader is None:
            return

        while not self._stop_event.wait(self._poll):
            try:
                sequence = reader.sequence()
                if sequence == self._last_sequence:
                    continue
                self._last_sequence = sequence
                text = reader.read_text()
            except Exception:  # noqa: BLE001
                logger.debug("Clipboard poll failed", exc_info=True)
                continue

            if not text:
                continue
            text = text.strip()
            if not text or text == self._last_text or len(text) > self._max_chars:
                continue
            self._last_text = text

            try:
                self._on_text(text)
            except Exception:  # noqa: BLE001 — a bad handler must not kill the watcher
                logger.exception("Clipboard handler failed")

    def stop(self) -> None:
        self._stop_event.set()
