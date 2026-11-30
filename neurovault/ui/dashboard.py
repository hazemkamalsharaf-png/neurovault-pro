"""Dashboard: create a snippet and let the local model analyse it."""

from __future__ import annotations

import json
import logging
import tkinter as tk
from typing import Optional

import customtkinter as ctk

from ..theme import (
    ACCENT_START,
    BG_BASE,
    BG_ELEVATED,
    BG_HOVER,
    BORDER_SUBTLE,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    MONO_FAMILY,
    STATUS_ERR,
    STATUS_OK,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from ..widgets import GlowBadge, SectionCard, StatusLabel, UiDispatcher

logger = logging.getLogger(__name__)

LANGUAGES = [
    "python",
    "javascript",
    "typescript",
    "html",
    "css",
    "sql",
    "bash",
    "json",
    "markdown",
    "plaintext",
]


class DashboardFrame(ctk.CTkFrame):
    """Editor for new snippets plus a live knowledge-base counter."""

    def __init__(self, parent, db, worker, dispatcher: UiDispatcher):
        super().__init__(parent, fg_color=BG_BASE)
        self._db = db
        self._worker = worker
        self._dispatcher = dispatcher
        self._busy = False
        self._pending: dict[str, bool] = {}

        # -- Header ---------------------------------------------------------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=40, pady=(32, 0))

        ctk.CTkLabel(
            header, text="Dashboard", font=(FONT_SEMIBOLD, 30), text_color=TEXT_PRIMARY
        ).pack(side="left")

        self.status_badge = GlowBadge(header, "Ready", STATUS_OK)
        self.status_badge.pack(side="right", pady=(8, 0))

        ctk.CTkLabel(
            header,
            text="Capture a snippet — the local model writes a summary and tags it.",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_SECONDARY,
        ).pack(anchor="w", pady=(4, 0))

        self.counter = ctk.CTkLabel(
            self, text="", font=(FONT_FAMILY, 12), text_color=TEXT_MUTED
        )
        self.counter.pack(anchor="w", padx=40, pady=(6, 0))

        # -- Editor ---------------------------------------------------------
        editor = SectionCard(self, "New Snippet")
        editor.pack(fill="both", expand=True, padx=40, pady=(12, 0))

        self.title_entry = ctk.CTkEntry(
            editor,
            height=48,
            corner_radius=12,
            fg_color=BG_ELEVATED,
            placeholder_text="Snippet title …",
            font=(FONT_SEMIBOLD, 14),
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.title_entry.pack(fill="x", padx=24, pady=(6, 0))

        lang_row = ctk.CTkFrame(editor, fg_color="transparent")
        lang_row.pack(fill="x", padx=24, pady=(14, 6))

        ctk.CTkLabel(
            lang_row,
            text="Language",
            font=(FONT_SEMIBOLD, 13),
            text_color=TEXT_SECONDARY,
        ).pack(side="left")

        self.lang_var = tk.StringVar(value="python")
        ctk.CTkOptionMenu(
            lang_row,
            values=LANGUAGES,
            variable=self.lang_var,
            fg_color=BG_ELEVATED,
            button_color=ACCENT_START,
            button_hover_color="#05c090",
            dropdown_fg_color=BG_ELEVATED,
            dropdown_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            width=170,
            height=36,
            corner_radius=10,
        ).pack(side="right")

        self.content_text = ctk.CTkTextbox(
            editor,
            height=260,
            corner_radius=12,
            fg_color=BG_ELEVATED,
            text_color=TEXT_PRIMARY,
            font=(MONO_FAMILY, 13),
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.content_text.pack(fill="both", expand=True, padx=24, pady=(8, 10))

        # -- Actions --------------------------------------------------------
        action_bar = ctk.CTkFrame(self, fg_color="transparent")
        action_bar.pack(fill="x", padx=40, pady=(14, 4))

        self.save_btn = ctk.CTkButton(
            action_bar,
            text="Save & Analyze",
            font=(FONT_SEMIBOLD, 14),
            fg_color=ACCENT_START,
            hover_color="#05c090",
            corner_radius=12,
            height=46,
            width=180,
            text_color="#04140f",
            command=self._on_save,
        )
        self.save_btn.pack(side="left")

        ctk.CTkButton(
            action_bar,
            text="Clear",
            font=(FONT_SEMIBOLD, 14),
            fg_color="transparent",
            hover_color=BG_HOVER,
            corner_radius=12,
            height=46,
            width=100,
            border_width=1,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_SECONDARY,
            command=self._on_clear,
        ).pack(side="left", padx=(12, 0))

        self.status_lbl = StatusLabel(self)
        self.status_lbl.pack(fill="x", padx=40, pady=(6, 24))

        self.refresh()

    # -- public API ---------------------------------------------------------

    def refresh(self) -> None:
        """Update the snippet counter (called whenever the page is shown)."""
        self.counter.configure(text=f"{self._db.count_snippets()} snippets in the vault")

    # -- handlers -----------------------------------------------------------

    def _on_save(self) -> None:
        if self._busy:
            return
        title = self.title_entry.get().strip()
        content = self.content_text.get("1.0", "end-1c").strip()
        language = self.lang_var.get()

        if not title or not content:
            self.status_lbl.show("Please fill in both a title and content.", STATUS_ERR)
            return

        snippet_id = self._db.save_snippet(title, language, content)
        self.refresh()
        self._set_busy(True)
        self.status_badge.set_status("Analysing", "#ffd166")
        self.status_lbl.show(
            f"Snippet saved (id={snippet_id}). Asking the local model…", ACCENT_START
        )
        self._pending = {"summary": False, "tags": False}

        self._worker.summarize(
            content, self._summary_callback(snippet_id, title)
        )
        self._worker.auto_tag(content, self._tags_callback(snippet_id, title))

    def _summary_callback(self, snippet_id: int, title: str):
        def callback(result: str, error: Optional[str]) -> None:
            self._dispatcher.post(self._apply_summary, snippet_id, title, result, error)

        return callback

    def _tags_callback(self, snippet_id: int, title: str):
        def callback(result: str, error: Optional[str]) -> None:
            self._dispatcher.post(self._apply_tags, snippet_id, title, result, error)

        return callback

    def _apply_summary(
        self, snippet_id: int, title: str, result: str, error: Optional[str]
    ) -> None:
        if error:
            logger.warning("Summary failed: %s", error)
        else:
            self._db.update_snippet_summary(snippet_id, result)
        self._mark_done("summary", title)

    def _apply_tags(
        self, snippet_id: int, title: str, result: str, error: Optional[str]
    ) -> None:
        if error:
            logger.warning("Tagging failed: %s", error)
        else:
            try:
                tags = json.loads(result)
                if isinstance(tags, list):
                    self._db.set_tags_for_snippet(snippet_id, tags)
            except (ValueError, TypeError):
                logger.warning("Could not parse tags: %r", result)
        self._mark_done("tags", title)

    def _mark_done(self, key: str, title: str) -> None:
        self._pending[key] = True
        if all(self._pending.values()):
            self._set_busy(False)
            self.status_badge.set_status("Ready", STATUS_OK)
            self.status_lbl.show(f"'{title}' saved and analysed.", STATUS_OK)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.save_btn.configure(state="disabled" if busy else "normal")

    def _on_clear(self) -> None:
        self.title_entry.delete(0, "end")
        self.content_text.delete("1.0", "end")
        self.status_lbl.show("")
        self.status_badge.set_status("Ready", STATUS_OK)
