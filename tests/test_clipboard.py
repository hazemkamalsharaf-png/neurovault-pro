"""Clipboard watcher tests using a fake reader (no real clipboard)."""

from __future__ import annotations

import time
import unittest
from typing import Optional

from neurovault.clipboard import ClipboardWatcher


class FakeReader:
    def __init__(self) -> None:
        self._sequence = 0
        self.text: Optional[str] = None

    def sequence(self) -> int:
        return self._sequence

    def read_text(self) -> Optional[str]:
        return self.text

    def push(self, text: Optional[str]) -> None:
        self._sequence += 1
        self.text = text


class ClipboardWatcherTests(unittest.TestCase):
    def _start(self, reader: FakeReader, **kwargs) -> tuple[ClipboardWatcher, list[str]]:
        seen: list[str] = []
        watcher = ClipboardWatcher(
            on_text=seen.append, reader=reader, poll_interval=0.02, **kwargs
        )
        watcher.start()
        return watcher, seen

    @staticmethod
    def _wait_for(predicate, timeout: float = 2.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def test_captures_new_text(self) -> None:
        reader = FakeReader()
        watcher, seen = self._start(reader)
        try:
            reader.push("hello")
            self.assertTrue(self._wait_for(lambda: seen == ["hello"]))
        finally:
            watcher.stop()

    def test_ignores_repeated_text(self) -> None:
        reader = FakeReader()
        watcher, seen = self._start(reader)
        try:
            reader.push("same")
            self.assertTrue(self._wait_for(lambda: seen == ["same"]))
            reader.push("same")
            time.sleep(0.15)
            self.assertEqual(seen, ["same"])
        finally:
            watcher.stop()

    def test_captures_text_after_a_non_text_clip(self) -> None:
        reader = FakeReader()
        watcher, seen = self._start(reader)
        try:
            reader.push(None)          # an image, for example
            time.sleep(0.1)
            reader.push("text again")
            self.assertTrue(self._wait_for(lambda: seen == ["text again"]))
        finally:
            watcher.stop()

    def test_skips_oversized_text(self) -> None:
        reader = FakeReader()
        watcher, seen = self._start(reader, max_chars=5)
        try:
            reader.push("x" * 50)
            time.sleep(0.15)
            self.assertEqual(seen, [])
        finally:
            watcher.stop()

    def test_stop_ends_the_thread(self) -> None:
        reader = FakeReader()
        watcher, _ = self._start(reader)
        watcher.stop()
        watcher.join(timeout=1.5)
        self.assertFalse(watcher.is_alive())

    def test_missing_reader_is_reported(self) -> None:
        watcher = ClipboardWatcher(on_text=lambda _: None, reader=FakeReader())
        watcher._reader = None  # simulate a platform without a Win32 clipboard
        self.assertFalse(watcher.available)
        watcher.run()  # returns immediately when there is no reader


if __name__ == "__main__":
    unittest.main()
