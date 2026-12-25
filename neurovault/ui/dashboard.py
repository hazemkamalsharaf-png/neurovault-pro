"""Dashboard: create a snippet and let the local model analyse it."""

from __future__ import annotations

import logging
import tkinter as tk
from typing import Optional

import customtkinter as ctk

from ..analysis import analyze_snippet
from ..languages import LANGUAGES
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
    STATUS_WARN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from ..widgets import GlowBadge, SectionCard, StatusLabel, UiDispatcher

logger = logging.getLogger(__name__)

class DashboardFrame(ctk.CTkFrame):
    """Editor for new snippets plus a live knowledge-base counter."""

    def __init__(self, parent, db, worker, dispatcher: UiDispatcher):
        super().__init__(parent, fg_color=BG_BASE)
        self._db = db
        self._worker = worker
        self._dispatcher = dispatcher
        self._busy = False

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
            button_color=BG_ELEVATED,
            button_hover_color=BG_HOVER,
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
        analyze_snippet(
            self._db, self._worker, self._dispatcher, snippet_id, content,
            lambda error: self._analysis_done(title, error),
        )

    def _analysis_done(self, title: str, error: Optional[str]) -> None:
        self._set_busy(False)
        self.status_badge.set_status("Ready", STATUS_OK)
        if error:
            self.status_lbl.show(
                f"'{title}' is saved, but the AI analysis failed: {error} "
                "Use Re-analyse in The Vault to try again.",
                STATUS_WARN,
            )
        else:
            self.status_lbl.show(f"'{title}' saved and analysed.", STATUS_OK)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.save_btn.configure(state="disabled" if busy else "normal")

    def _on_clear(self) -> None:
        self.title_entry.delete(0, "end")
        self.content_text.delete("1.0", "end")
        if not self._busy:
            self.status_lbl.show("")
