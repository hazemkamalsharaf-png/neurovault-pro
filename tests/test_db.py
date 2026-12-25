"""Database layer tests (no GUI required)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from neurovault.db import DbManager


class DbManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = DbManager(Path(self._tmp.name) / "test.db")
        self.db.init_schema()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # -- ranking and export ------------------------------------------------

    def test_ranking_prefers_relevance_over_recency(self) -> None:
        best = self.db.save_snippet("SQLite WAL", "python", "sqlite wal python locking")
        for index in range(8):
            self.db.save_snippet(f"Hello {index}", "python", "print('python')")
        ranked = self.db.rank_snippets(["sqlite", "wal", "python"], limit=5)
        self.assertEqual(ranked[0]["id"], best)
        self.assertEqual(len(ranked), 5)
        self.assertEqual(self.db.rank_snippets([]), [])

    def test_ranking_finds_arabic_words_with_attached_particles(self) -> None:
        wanted = self.db.save_snippet("ملاحظات", "plaintext", "خطوات الترجمة الأدبية")
        self.db.save_snippet("آخر", "plaintext", "كلام عام")
        self.assertEqual(self.db.rank_snippets(["ترجمة"])[0]["id"], wanted)

    def test_search_treats_wildcards_literally(self) -> None:
        self.db.save_snippet("Plain", "python", "nothing here")
        wanted = self.db.save_snippet("Rate", "python", "a 100% rate")
        self.assertEqual([r["id"] for r in self.db.search_snippets("%")], [wanted])
        self.assertEqual(self.db.search_snippets("_"), [])

    def test_update_keeps_summary_and_tags(self) -> None:
        snippet_id = self.db.save_snippet("Old", "python", "old", "summary")
        self.db.set_tags_for_snippet(snippet_id, ["tag"])
        self.db.update_snippet(snippet_id, "New", "SQL", "new")
        snippet = self.db.get_snippet(snippet_id)
        assert snippet is not None
        self.assertEqual(
            (snippet["title"], snippet["language"], snippet["content"], snippet["summary"]),
            ("New", "sql", "new", "summary"),
        )
        self.assertEqual(self.db.get_tags_for_snippet(snippet_id), ["tag"])

    def test_backup_and_json_export(self) -> None:
        snippet_id = self.db.save_snippet("ملاحظة", "python", "content")
        self.db.set_tags_for_snippet(snippet_id, ["a", "b"])
        root = Path(self._tmp.name)
        copy = DbManager(self.db.backup(root / "copy.db"))
        self.assertEqual(copy.count_snippets(), 1)
        self.assertEqual(self.db.export_json(root / "out.json"), 1)
        data = json.loads((root / "out.json").read_text(encoding="utf-8"))
        self.assertEqual(data["snippets"][0]["title"], "ملاحظة")
        self.assertEqual(data["snippets"][0]["tags"], ["a", "b"])
        with self.assertRaises(ValueError):
            self.db.backup(self.db.path)

    # -- snippets -----------------------------------------------------------

    def test_save_and_get_snippet(self) -> None:
        snippet_id = self.db.save_snippet("Async pool", "python", "await pool.acquire()")
        snippet = self.db.get_snippet(snippet_id)
        self.assertIsNotNone(snippet)
        assert snippet is not None
        self.assertEqual(snippet["title"], "Async pool")
        self.assertEqual(snippet["language"], "python")
        self.assertEqual(snippet["content"], "await pool.acquire()")
        self.assertEqual(snippet["summary"], "")

    def test_list_is_newest_first(self) -> None:
        first = self.db.save_snippet("First", "python", "one")
        second = self.db.save_snippet("Second", "python", "two")
        ids = [row["id"] for row in self.db.get_all_snippets()]
        self.assertEqual(ids, [second, first])

    def test_update_summary_and_count(self) -> None:
        snippet_id = self.db.save_snippet("S", "sql", "SELECT 1")
        self.db.update_snippet_summary(snippet_id, "Runs a trivial query.")
        snippet = self.db.get_snippet(snippet_id)
        assert snippet is not None
        self.assertEqual(snippet["summary"], "Runs a trivial query.")
        self.assertEqual(self.db.count_snippets(), 1)

    def test_delete_removes_tags(self) -> None:
        snippet_id = self.db.save_snippet("S", "python", "x = 1")
        self.db.set_tags_for_snippet(snippet_id, ["math"])
        self.db.delete_snippet(snippet_id)
        self.assertIsNone(self.db.get_snippet(snippet_id))
        self.assertEqual(self.db.get_tags_for_snippet(snippet_id), [])

    # -- search -------------------------------------------------------------

    def test_search_matches_content_and_returns_it(self) -> None:
        snippet_id = self.db.save_snippet(
            "Connection pool", "python", "SQLITE_BUSY means the writer lock is held"
        )
        results = self.db.search_snippets("SQLITE_BUSY")
        self.assertEqual([row["id"] for row in results], [snippet_id])
        self.assertIn("content", results[0])

    def test_search_all_requires_every_term(self) -> None:
        self.db.save_snippet("A", "python", "alpha beta")
        self.db.save_snippet("B", "python", "alpha gamma")
        self.assertEqual(len(self.db.search_snippets("alpha beta", match="all")), 1)
        self.assertEqual(len(self.db.search_snippets("alpha beta", match="any")), 2)

    def test_search_empty_returns_everything(self) -> None:
        self.db.save_snippet("A", "python", "alpha")
        self.db.save_snippet("B", "python", "beta")
        self.assertEqual(len(self.db.search_snippets("   ")), 2)

    # -- tags ---------------------------------------------------------------

    def test_tags_are_normalised(self) -> None:
        snippet_id = self.db.save_snippet("S", "python", "x")
        self.db.set_tags_for_snippet(snippet_id, [" Python ", "python", "SQL"])
        self.assertEqual(self.db.get_tags_for_snippet(snippet_id), ["python", "sql"])

    def test_set_tags_replaces_previous(self) -> None:
        snippet_id = self.db.save_snippet("S", "python", "x")
        self.db.set_tags_for_snippet(snippet_id, ["one", "two"])
        self.db.set_tags_for_snippet(snippet_id, ["three"])
        self.assertEqual(self.db.get_tags_for_snippet(snippet_id), ["three"])

    def test_all_tags_counts_usage(self) -> None:
        first = self.db.save_snippet("A", "python", "x")
        second = self.db.save_snippet("B", "python", "y")
        self.db.set_tags_for_snippet(first, ["shared"])
        self.db.set_tags_for_snippet(second, ["shared", "solo"])
        self.assertEqual(self.db.all_tags()[0], "shared")

    # -- chat history -------------------------------------------------------

    def test_chat_history_returns_latest_in_order(self) -> None:
        for index in range(60):
            role = "user" if index % 2 == 0 else "assistant"
            self.db.append_chat_message(role, f"message {index}")
        history = self.db.get_chat_history(10)
        self.assertEqual(len(history), 10)
        self.assertEqual(history[0]["content"], "message 50")
        self.assertEqual(history[-1]["content"], "message 59")

    def test_clear_chat_history(self) -> None:
        self.db.append_chat_message("user", "hello")
        self.db.clear_chat_history()
        self.assertEqual(self.db.get_chat_history(), [])


if __name__ == "__main__":
    unittest.main()
