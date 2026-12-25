"""GUI smoke test: build the window, visit every page, tear it down."""

from __future__ import annotations

import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

from neurovault.db import DbManager
from neurovault.settings import SettingsManager


class FakeWorker:
    """Answers at once; ``error`` makes every request fail."""

    def __init__(self) -> None:
        self.error: str | None = None
        self.chats: list[list[dict]] = []
        self.pings = 0

    def _reply(self, callback, text: str) -> None:
        callback("" if self.error else text, self.error)

    def summarize(self, _content, callback) -> None:
        self._reply(callback, "A summary.")

    def auto_tag(self, _content, callback) -> None:
        self._reply(callback, '["one", "two"]')

    def chat(self, messages, callback) -> None:
        self.chats.append(messages)
        self._reply(callback, "An answer.")

    def is_available(self) -> bool:
        self.pings += 1
        return self.error is None

    def stop(self) -> None:
        pass


class UiSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)

        self.db = DbManager(root / "ui.db")
        self.db.init_schema()
        self.settings = SettingsManager(root / "settings.json")
        # Never touch the developer's real clipboard during tests.
        self.settings.set_clipboard_enabled(False)
        self.worker = FakeWorker()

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

    def _pump(self, condition, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            self.app.update()
            time.sleep(0.005)

    def test_dashboard_reports_a_failed_analysis(self) -> None:
        page = self.app._pages[0]
        for error, expected in (("offline", "failed"), (None, "saved and analysed")):
            self.worker.error = error
            page.title_entry.delete(0, "end")
            page.title_entry.insert(0, "T")
            page.content_text.insert("1.0", "code")
            page._on_save()
            self._pump(lambda: not page._busy)
            self.assertIn(expected, page.status_lbl.cget("text"))
            self.assertEqual(self.db.count_snippets() > 0, True)

    def test_failed_question_is_not_sent_again(self) -> None:
        chat = self.app._pages[3]
        self.worker.error = "offline"
        chat.entry.insert(0, "first")
        chat.send()
        self._pump(lambda: not chat._sending)
        self.assertEqual(chat.entry.get(), "first")
        self.assertEqual(self.db.get_chat_history(), [])

        self.worker.error = None
        chat.entry.delete(0, "end")
        chat.entry.insert(0, "second")
        chat.send()
        self._pump(lambda: not chat._sending)
        self.assertEqual([m["content"] for m in self.worker.chats[-1]], ["second"])
        self.assertEqual(len(self.db.get_chat_history()), 2)
        self.assertNotIn("Thinking", chat.display.get("1.0", "end"))

    def test_opening_chat_often_keeps_one_status_poll(self) -> None:
        chat = self.app._pages[3]
        jobs = set()
        for _ in range(5):
            self.app.show_page(3)
            self.app.show_page(0)
            jobs.add(chat._status_job)
        waiting = set(self.app.tk.splitlist(self.app.tk.call("after", "info")))
        self.assertEqual(len(jobs & waiting), 1)

    def test_long_clip_history_opens_quickly_in_pages(self) -> None:
        for index in range(100):
            self.db.add_clip(f"clip {index} " + "word " * 40)
        self.app.deiconify()
        self.app.show_page(2)
        started = time.monotonic()
        self.app.update()
        self.assertLess(time.monotonic() - started, 10)
        page = self.app._pages[2]
        self.assertEqual(len(page._rows), 40)
        page._show_more()
        self.assertEqual(len(page._rows), 80)

    def test_edit_and_reanalyse(self) -> None:
        from neurovault.ui.vault import SnippetEditor

        snippet_id = self.db.save_snippet("Old", "python", "x")
        vault = self.app._pages[1]
        vault.refresh()
        vault.select_snippet(snippet_id)
        vault._edit_selected()
        editor = next(w for w in vault.winfo_children() if isinstance(w, SnippetEditor))
        editor.title_entry.delete(0, "end")
        editor.title_entry.insert(0, "New")
        editor.save()
        self.assertEqual(self.db.get_snippet(snippet_id)["title"], "New")
        vault._analyze_selected()
        self._pump(lambda: self.db.get_tags_for_snippet(snippet_id) == ["one", "two"])
        self.assertEqual(self.db.get_snippet(snippet_id)["summary"], "A summary.")

    def test_code_and_docx_import(self) -> None:
        from docx import Document

        from neurovault.languages import language_for
        from neurovault.ui.vault import VaultFrame

        root = Path(self._tmp.name)
        code = root / "bot.cs"
        code.write_text("class Bot {}", encoding="utf-8-sig")
        self.assertEqual(VaultFrame._extract_text(code), "class Bot {}")
        self.assertEqual(language_for(".cs"), "csharp")

        document = Document()
        document.add_paragraph("Before")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text, table.cell(0, 1).text = "a", "b"
        document.save(root / "t.docx")
        self.assertEqual(VaultFrame._extract_text(root / "t.docx"), "Before\na | b")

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
