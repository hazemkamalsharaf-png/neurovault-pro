"""SQLite persistence layer for snippets, tags and chat history.

All writes share one lock because the AI worker thread and the UI thread both
talk to the database.  Reads use short-lived connections with WAL enabled.
"""

from __future__ import annotations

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
            pattern = f"%{term}%"
            conditions.append(
                "(title LIKE ? OR summary LIKE ? OR content LIKE ?)"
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

    def append_chat_message(self, role: str, content: str) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                "INSERT INTO chat_history (role, content, timestamp) "
                "VALUES (?, ?, ?)",
                (role, content, _utc_now()),
            )
            conn.commit()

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
                conditions.append("content LIKE ?")
                params.append(f"%{term}%")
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
