"""Clipboard history storage tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from neurovault.db import DbManager


class ClipStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = DbManager(Path(self._tmp.name) / "clips.db")
        self.db.init_schema()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_add_and_read(self) -> None:
        clip_id = self.db.add_clip("hello clipboard")
        self.assertIsNotNone(clip_id)
        clip = self.db.get_clip(int(clip_id))
        assert clip is not None
        self.assertEqual(clip["content"], "hello clipboard")
        self.assertEqual(clip["pinned"], 0)

    def test_empty_clip_is_ignored(self) -> None:
        self.assertIsNone(self.db.add_clip("   \n\t "))

    def test_consecutive_duplicate_is_ignored(self) -> None:
        self.assertIsNotNone(self.db.add_clip("same"))
        self.assertIsNone(self.db.add_clip("same"))
        self.assertEqual(self.db.count_clips(), 1)

    def test_non_consecutive_duplicate_is_kept(self) -> None:
        self.db.add_clip("one")
        self.db.add_clip("two")
        self.assertIsNotNone(self.db.add_clip("one"))
        self.assertEqual(self.db.count_clips(), 3)

    def test_long_content_is_truncated(self) -> None:
        self.db.add_clip("x" * 50, max_chars=10)
        self.assertEqual(len(self.db.get_clips()[0]["content"]), 10)

    def test_newest_first_and_pinned_first(self) -> None:
        first = int(self.db.add_clip("first") or 0)
        second = int(self.db.add_clip("second") or 0)
        third = int(self.db.add_clip("third") or 0)
        self.db.toggle_clip_pin(first)
        order = [clip["id"] for clip in self.db.get_clips()]
        self.assertEqual(order, [first, third, second])

    def test_search(self) -> None:
        self.db.add_clip("pip install customtkinter")
        self.db.add_clip("SELECT * FROM users")
        results = self.db.get_clips("customtkinter")
        self.assertEqual(len(results), 1)
        self.assertIn("pip install", results[0]["content"])

    def test_toggle_pin(self) -> None:
        clip_id = int(self.db.add_clip("pin me") or 0)
        self.assertEqual(self.db.toggle_clip_pin(clip_id), 1)
        self.assertEqual(self.db.count_clips(pinned_only=True), 1)
        self.assertEqual(self.db.toggle_clip_pin(clip_id), 0)
        self.assertEqual(self.db.count_clips(pinned_only=True), 0)

    def test_clear_unpinned_keeps_pinned(self) -> None:
        keep = int(self.db.add_clip("keep") or 0)
        self.db.add_clip("drop one")
        self.db.add_clip("drop two")
        self.db.toggle_clip_pin(keep)

        removed = self.db.clear_unpinned_clips()

        self.assertEqual(removed, 2)
        self.assertEqual([clip["id"] for clip in self.db.get_clips()], [keep])

    def test_prunes_old_unpinned_clips(self) -> None:
        for index in range(8):
            self.db.add_clip(f"clip {index}", keep=3)
        self.assertEqual(self.db.count_clips(), 3)
        self.assertEqual(
            [clip["content"] for clip in reversed(self.db.get_clips())],
            ["clip 5", "clip 6", "clip 7"],
        )

    def test_delete_clip(self) -> None:
        clip_id = int(self.db.add_clip("bye") or 0)
        self.db.delete_clip(clip_id)
        self.assertEqual(self.db.count_clips(), 0)


if __name__ == "__main__":
    unittest.main()
