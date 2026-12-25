"""SQLite persistence layer for snippets, tags and chat history.

All writes share one lock because the AI worker thread and the UI thread both
talk to the database.  Reads use short-lived connections with WAL enabled.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional

from . import paths

SCHEMA_VERSION = 2

_CREATE_SNIPPETS = """
CREATE TABLE IF NOT EXISTS snippets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL,
    language    TEXT    NOT NULL DEFAULT 'plaintext',
    content     TEXT    NOT NULL,
    summary     TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL
);
"""

_CREATE_TAGS = """
CREATE TABLE IF NOT EXISTS tags (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    snippet_id  INTEGER NOT NULL REFERENCES snippets(id) ON DELETE CASCADE,
    tag_name    TEXT    NOT NULL
);
"""

_CREATE_CHAT_HISTORY = """
CREATE TABLE IF NOT EXISTS chat_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    role        TEXT    NOT NULL,
    content     TEXT    NOT NULL,
    timestamp   TEXT    NOT NULL
);
"""

_CREATE_CLIPS = """
CREATE TABLE IF NOT EXISTS clips (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    content     TEXT    NOT NULL,
    source      TEXT    NOT NULL DEFAULT 'clipboard',
    created_at  TEXT    NOT NULL,
    pinned      INTEGER NOT NULL DEFAULT 0
);
"""

_CREATE_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_tags_snippet ON tags(snippet_id);
CREATE INDEX IF NOT EXISTS idx_snippets_created ON snippets(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_clips_created ON clips(id DESC);
"""

_SNIPPET_COLUMNS = "id, title, language, summary, created_at"
_SNIPPET_COLUMNS_FULL = "id, title, language, content, summary, created_at"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def like_pattern(term: str) -> str:
    """``%term%`` with LIKE wildcards inside *term* taken literally."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class DbManager:
    """Single-file SQLite wrapper used by the whole application."""

    def __init__(self, db_path: str | Path | None = None):
        self._db_path = Path(db_path) if db_path is not None else paths.db_path()
        self._lock = threading.Lock()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)

    # -- lifecycle ----------------------------------------------------------

    @property
    def path(self) -> Path:
        return self._db_path

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Commit on success and always close.

        ``sqlite3.Connection`` used as a context manager commits but does *not*
        close, which leaks file handles on Windows (and blocks temp cleanup).
        """
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Create tables/indexes if missing and record the schema version."""
        with self._lock, self._connection() as conn:
            conn.executescript(_CREATE_SNIPPETS)
            conn.executescript(_CREATE_TAGS)
            conn.executescript(_CREATE_CHAT_HISTORY)
            conn.executescript(_CREATE_CLIPS)
            conn.executescript(_CREATE_INDEXES)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version < SCHEMA_VERSION:
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.commit()

    # -- snippets -----------------------------------------------------------

    def save_snippet(
        self,
        title: str,
        language: str,
        content: str,
        summary: str = "",
    ) -> int:
        title = title.strip() or "Untitled"
        language = (language or "plaintext").strip().lower()
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                "INSERT INTO snippets (title, language, content, summary, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (title, language, content, summary, _utc_now()),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def update_snippet_summary(self, snippet_id: int, summary: str) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                "UPDATE snippets SET summary = ? WHERE id = ?",
                (summary.strip(), snippet_id),
            )
            conn.commit()

    def update_snippet(
        self, snippet_id: int, title: str, language: str, content: str
    ) -> None:
        """Store an edited snippet; the summary and tags are left alone."""
        with self._lock, self._connection() as conn:
            conn.execute(
                "UPDATE snippets SET title = ?, language = ?, content = ? WHERE id = ?",
                (
                    title.strip() or "Untitled",
                    (language or "plaintext").strip().lower(),
                    content,
                    snippet_id,
                ),
            )

    def get_snippet(self, snippet_id: int) -> Optional[dict]:
        with self._connection() as conn:
            row = conn.execute(
                f"SELECT {_SNIPPET_COLUMNS_FULL} FROM snippets WHERE id = ?",
                (snippet_id,),
            ).fetchone()
            return dict(row) if row else None

    def get_all_snippets(self) -> list[dict]:
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT {_SNIPPET_COLUMNS} FROM snippets "
                "ORDER BY datetime(created_at) DESC, id DESC"
            ).fetchall()
            return [dict(row) for row in rows]

    def count_snippets(self) -> int:
        with self._connection() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM snippets").fetchone()[0])

    def delete_snippet(self, snippet_id: int) -> None:
        with self._lock, self._connection() as conn:
            conn.execute("DELETE FROM snippets WHERE id = ?", (snippet_id,))
            conn.commit()

    # -- search -------------------------------------------------------------

    def search_snippets(self, query: str, match: str = "all") -> list[dict]:
        """Search title, summary and content.

        ``match="all"`` requires every keyword (AND), ``match="any"`` requires
        at least one (OR).  Returns full rows so callers can build RAG context.
        """
        terms = [term for term in query.split() if term.strip()]
        if not terms:
            return self.get_all_snippets()

        conditions: list[str] = []
        params: list[str] = []
        for term in terms:
            pattern = like_pattern(term)
            conditions.append(
                "(title LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\' "
                "OR content LIKE ? ESCAPE '\\')"
            )
            params.extend([pattern, pattern, pattern])

        joiner = " AND " if match == "all" else " OR "
        sql = (
            f"SELECT {_SNIPPET_COLUMNS_FULL} FROM snippets WHERE "
            + joiner.join(conditions)
            + " ORDER BY datetime(created_at) DESC, id DESC"
        )
        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]

    def rank_snippets(self, keywords: Iterable[str], limit: int = 5) -> list[dict]:
        """Best matches for *keywords*, most relevant first.

        Rare words weigh more than common ones, and a hit in the title or tags
        counts more than one buried in the content.  Matching is by substring,
        so Arabic words with attached particles are found too.
        """
        terms = list(dict.fromkeys(k.lower() for k in keywords if k.strip()))
        rows = self.search_snippets(" ".join(terms), match="any") if terms else []
        if not rows:
            return []
        with self._connection() as conn:
            tags: dict[int, str] = {}
            for row in conn.execute("SELECT snippet_id, tag_name FROM tags"):
                tags[row[0]] = f"{tags.get(row[0], '')} {row[1]}"
            total = int(conn.execute("SELECT COUNT(*) FROM snippets").fetchone()[0])

        scores = [0.0] * len(rows)
        for term in terms:
            hits = []
            for index, row in enumerate(rows):
                count = row["content"].lower().count(term)
                hit = math.log1p(count)
                hit += 4.0 * (term in row["title"].lower())
                hit += 3.0 * (term in tags.get(row["id"], ""))
                hit += 1.5 * (term in row["summary"].lower())
                if hit:
                    hits.append((index, hit))
            if hits:
                weight = math.log(1 + total / len(hits))
                for index, hit in hits:
                    scores[index] += weight * hit
        # ``rows`` is newest first and the sort is stable, so ties favour recent ones.
        order = sorted(range(len(rows)), key=lambda i: -scores[i])
        return [rows[i] for i in order[: int(limit)]]

    def recent_snippets(self, limit: int = 10) -> list[dict]:
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT {_SNIPPET_COLUMNS_FULL} FROM snippets "
                "ORDER BY datetime(created_at) DESC, id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(row) for row in rows]

    # -- tags ---------------------------------------------------------------

    def get_tags_for_snippet(self, snippet_id: int) -> list[str]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT DISTINCT tag_name FROM tags WHERE snippet_id = ? "
                "ORDER BY tag_name",
                (snippet_id,),
            ).fetchall()
            return [row["tag_name"] for row in rows]

    def set_tags_for_snippet(
        self, snippet_id: int, tags: Iterable[str]
    ) -> None:
        cleaned = sorted({tag.strip().lower() for tag in tags if tag.strip()})
        with self._lock, self._connection() as conn:
            conn.execute(
                "DELETE FROM tags WHERE snippet_id = ?", (snippet_id,)
            )
            if cleaned:
                conn.executemany(
                    "INSERT INTO tags (snippet_id, tag_name) VALUES (?, ?)",
                    [(snippet_id, tag) for tag in cleaned],
                )
            conn.commit()

    def all_tags(self) -> list[str]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT tag_name, COUNT(*) AS uses FROM tags "
                "GROUP BY tag_name ORDER BY uses DESC, tag_name"
            ).fetchall()
            return [row["tag_name"] for row in rows]

    # -- chat history -------------------------------------------------------

    def append_chat_message(self, role: str, content: str) -> int:
        with self._lock, self._connection() as conn:
            cursor = conn.execute(
                "INSERT INTO chat_history (role, content, timestamp) "
                "VALUES (?, ?, ?)",
                (role, content, _utc_now()),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def delete_chat_message(self, message_id: int) -> None:
        with self._lock, self._connection() as conn:
            conn.execute("DELETE FROM chat_history WHERE id = ?", (message_id,))

    def get_chat_history(self, limit: int = 50) -> list[dict]:
        """Return the *latest* ``limit`` messages in chronological order."""
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT role, content, timestamp FROM chat_history "
                "ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(row) for row in reversed(rows)]

    def clear_chat_history(self) -> None:
        with self._lock, self._connection() as conn:
            conn.execute("DELETE FROM chat_history")
            conn.commit()

    # -- clipboard history --------------------------------------------------

    def add_clip(
        self,
        content: str,
        source: str = "clipboard",
        max_chars: int = 200_000,
        keep: int = 1_000,
    ) -> Optional[int]:
        """Store a clipboard entry, skipping empties and repeats.

        Returns the new row id, or ``None`` when nothing was stored.
        """
        text = (content or "").replace("\x00", "").strip()
        if not text:
            return None
        if len(text) > max_chars:
            text = text[:max_chars]

        with self._lock, self._connection() as conn:
            last = conn.execute(
                "SELECT content FROM clips ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if last is not None and last["content"] == text:
                return None
            cursor = conn.execute(
                "INSERT INTO clips (content, source, created_at) VALUES (?, ?, ?)",
                (text, source, _utc_now()),
            )
            conn.execute(
                "DELETE FROM clips WHERE pinned = 0 AND id NOT IN ("
                "  SELECT id FROM clips WHERE pinned = 0 "
                "  ORDER BY id DESC LIMIT ?"
                ")",
                (int(keep),),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def get_clips(self, query: str = "", limit: int = 200) -> list[dict]:
        """Return pinned clips first, then newest first."""
        terms = [term for term in (query or "").split() if term.strip()]
        sql = "SELECT id, content, source, created_at, pinned FROM clips"
        params: list = []
        if terms:
            conditions = []
            for term in terms:
                conditions.append("content LIKE ? ESCAPE '\\'")
                params.append(like_pattern(term))
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY pinned DESC, id DESC LIMIT ?"
        params.append(int(limit))
        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]

    def get_clip(self, clip_id: int) -> Optional[dict]:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT id, content, source, created_at, pinned FROM clips WHERE id = ?",
                (clip_id,),
            ).fetchone()
            return dict(row) if row else None

    def toggle_clip_pin(self, clip_id: int) -> int:
        """Flip the pin flag and return the new state (0 or 1)."""
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT pinned FROM clips WHERE id = ?", (clip_id,)
            ).fetchone()
            if row is None:
                return 0
            new_state = 0 if row["pinned"] else 1
            conn.execute(
                "UPDATE clips SET pinned = ? WHERE id = ?", (new_state, clip_id)
            )
            conn.commit()
            return new_state

    def delete_clip(self, clip_id: int) -> None:
        with self._lock, self._connection() as conn:
            conn.execute("DELETE FROM clips WHERE id = ?", (clip_id,))
            conn.commit()

    def clear_unpinned_clips(self) -> int:
        """Delete every clip that is not pinned; returns how many were removed."""
        with self._lock, self._connection() as conn:
            cursor = conn.execute("DELETE FROM clips WHERE pinned = 0")
            conn.commit()
            return int(cursor.rowcount or 0)

    def count_clips(self, pinned_only: bool = False) -> int:
        sql = "SELECT COUNT(*) FROM clips"
        if pinned_only:
            sql += " WHERE pinned = 1"
        with self._connection() as conn:
            return int(conn.execute(sql).fetchone()[0])

    # -- backup -------------------------------------------------------------

    def backup(self, target: str | Path) -> Path:
        """Copy the whole database safely, even while it is in use."""
        target = Path(target)
        if target.resolve() == self._db_path.resolve():
            raise ValueError("Choose a file other than the live database.")
        source, copy = self.connect(), sqlite3.connect(str(target))
        try:
            source.backup(copy)
        finally:
            copy.close()
            source.close()
        return target

    def export_json(self, target: str | Path) -> int:
        """Write every snippet with its tags as JSON; returns how many."""
        with self._connection() as conn:
            rows = [
                dict(row)
                for row in conn.execute(
                    f"SELECT {_SNIPPET_COLUMNS_FULL} FROM snippets ORDER BY id"
                )
            ]
            tags: dict[int, list[str]] = {}
            for row in conn.execute(
                "SELECT snippet_id, tag_name FROM tags ORDER BY tag_name"
            ):
                tags.setdefault(row[0], []).append(row[1])
        for row in rows:
            row["tags"] = tags.get(row["id"], [])
        with open(target, "w", encoding="utf-8") as handle:
            json.dump({"snippets": rows}, handle, ensure_ascii=False, indent=2)
        return len(rows)
