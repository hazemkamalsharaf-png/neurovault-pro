"""GUI smoke test: build the window, visit every page, tear it down."""

from __future__ import annotations

import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from neurovault.db import DbManager
from neurovault.settings import SettingsManager
from neurovault.worker import AiWorker


class UiSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)

        self.db = DbManager(root / "ui.db")
        self.db.init_schema()
        self.settings = SettingsManager(root / "settings.json")
        # Never touch the developer's real clipboard during tests.
        self.settings.set_clipboard_enabled(False)
        self.worker = AiWorker(self.settings)

        try:
            from neurovault.ui.app import NeuroVaultApp
        except ImportError as exc:  # pragma: no cover
            self.skipTest(f"GUI stack unavailable: {exc}")

        try:
            self.app = NeuroVaultApp(
                db=self.db, worker=self.worker, settings_mgr=self.settings
            )
        except tk.TclError as exc:  # pragma: no cover — headless session
            self.skipTest(f"No display available: {exc}")

        self.app.withdraw()
        self.app.update_idletasks()

    def tearDown(self) -> None:
        try:
            self.app._on_close()
        except tk.TclError:
            pass
        self._tmp.cleanup()

    def test_every_page_can_be_shown(self) -> None:
        for index in (1, 2, 3, 4, 0):
            self.app.show_page(index)
            self.app.update_idletasks()
            self.assertEqual(self.app._current_index, index)

    def test_snippet_can_be_selected_in_the_vault(self) -> None:
        snippet_id = self.db.save_snippet("Smoke", "python", "print('hello')")
        vault = self.app._pages[1]
        vault.refresh()
        self.app.update_idletasks()
        vault.select_snippet(snippet_id)
        self.assertIn("Smoke", vault.detail_title.cget("text"))
        self.assertEqual(vault.delete_btn.cget("state"), "normal")

    def test_dashboard_counter_reflects_database(self) -> None:
        self.db.save_snippet("One", "python", "a")
        self.db.save_snippet("Two", "python", "b")
        dashboard = self.app._pages[0]
        dashboard.refresh()
        self.assertIn("2 snippets", dashboard.counter.cget("text"))

    def test_clips_page_lists_captured_clips(self) -> None:
        self.db.add_clip("first copied thing")
        self.db.add_clip("second copied thing")
        clips_page = self.app._pages[2]
        clips_page.refresh()
        self.app.update_idletasks()
        self.assertEqual(len(clips_page._rows), 2)
        self.assertIn("2 clips stored", clips_page.status_lbl.cget("text"))

    def test_clip_can_be_promoted_to_a_snippet(self) -> None:
        clip_id = self.db.add_clip("SELECT 1;")
        clip = self.db.get_clip(int(clip_id))
        assert clip is not None
        before = self.db.count_snippets()
        self.app._pages[2].save_to_vault(clip)
        self.assertEqual(self.db.count_snippets(), before + 1)

    def test_txt_import_extraction(self) -> None:
        sample = Path(self._tmp.name) / "notes.txt"
        sample.write_text("hello from a text file", encoding="utf-8")
        from neurovault.ui.vault import VaultFrame

        self.assertEqual(
            VaultFrame._extract_text(sample), "hello from a text file"
        )

    def test_unsupported_import_is_rejected(self) -> None:
        sample = Path(self._tmp.name) / "binary.exe"
        sample.write_bytes(b"MZ")
        from neurovault.ui.vault import VaultFrame

        with self.assertRaises(RuntimeError):
            VaultFrame._extract_text(sample)


if __name__ == "__main__":
    unittest.main()
