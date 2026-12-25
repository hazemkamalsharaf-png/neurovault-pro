"""Clips: clipboard history captured from the Win32 clipboard."""

from __future__ import annotations

import logging
from datetime import datetime
from tkinter import messagebox

import customtkinter as ctk

from ..analysis import analyze_snippet
from ..clipboard import ClipboardWatcher, win32_clipboard
from ..theme import (
    ACCENT_START,
    BG_BASE,
    BG_ELEVATED,
    BG_HOVER,
    BORDER_SUBTLE,
    ERR_BORDER,
    ERR_TINT,
    ERR_TINT_HOVER,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    STATUS_ERR,
    STATUS_OK,
    STATUS_WARN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from ..widgets import Debouncer, EllipsisLabel, SectionCard, StatusLabel, UiDispatcher

logger = logging.getLogger(__name__)

PREVIEW_CHARS = 220
PAGE_SIZE = 40


def _preview(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) <= PREVIEW_CHARS:
        return flat
    return flat[: PREVIEW_CHARS - 1].rstrip() + "…"


def _meta(clip: dict) -> str:
    try:
        stamp = datetime.fromisoformat(clip["created_at"]).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        stamp = clip.get("created_at", "")
    pinned = "  •  pinned" if clip.get("pinned") else ""
    return f"{stamp}  •  {len(clip['content']):,} chars{pinned}"


class ClipRow(ctk.CTkFrame):
    """One clipboard entry with pin / copy / save / delete actions."""

    def __init__(self, parent, clip: dict, actions):
        super().__init__(parent, fg_color=BG_ELEVATED, corner_radius=10)
        self.clip = clip
        self._actions = actions

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="x", padx=12, pady=(8, 2))

        EllipsisLabel(
            body, _preview(clip["content"]), FONT_FAMILY, 13, TEXT_PRIMARY, BG_ELEVATED
        ).pack(side="left", fill="x", expand=True)

        self._action_button(body, "Unpin" if clip.get("pinned") else "Pin", self._pin)
        self._action_button(body, "Copy", self._copy)
        self._action_button(body, "Vault", self._to_vault)
        self._action_button(body, "✕", self._delete, danger=True)

        ctk.CTkLabel(
            self,
            text=_meta(clip),
            font=(FONT_FAMILY, 10),
            text_color=TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", padx=13, pady=(0, 7))

    def _action_button(self, parent, text: str, command, danger: bool = False) -> None:
        ctk.CTkButton(
            parent,
            text=text,
            font=(FONT_SEMIBOLD, 10),
            width=52 if text != "Vault" else 58,
            height=26,
            corner_radius=8,
            border_width=1,
            border_color=ERR_BORDER if danger else BORDER_SUBTLE,
            fg_color=ERR_TINT if danger else "transparent",
            hover_color=ERR_TINT_HOVER if danger else BG_HOVER,
            text_color=STATUS_ERR if danger else TEXT_SECONDARY,
            command=command,
        ).pack(side="right", padx=(6, 0))

    # -- actions ------------------------------------------------------------

    def _pin(self) -> None:
        self._actions.toggle_pin(self.clip["id"])

    def _copy(self) -> None:
        self._actions.copy(self.clip["content"])

    def _to_vault(self) -> None:
        self._actions.save_to_vault(self.clip)

    def _delete(self) -> None:
        self._actions.delete(self.clip)


class ClipsFrame(ctk.CTkFrame):
    """Clipboard history with pinning, search and one-click promotion."""

    def __init__(self, parent, db, worker, settings_mgr, dispatcher: UiDispatcher):
        super().__init__(parent, fg_color=BG_BASE)
        self._db = db
        self._worker = worker
        self._limit = PAGE_SIZE
        self._settings = settings_mgr
        self._dispatcher = dispatcher
        self._watcher: ClipboardWatcher | None = None
        self._rows: list[ClipRow] = []

        # -- Header ---------------------------------------------------------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=40, pady=(32, 0))

        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", anchor="n")
        ctk.CTkLabel(
            titles, text="Clips", font=(FONT_SEMIBOLD, 30), text_color=TEXT_PRIMARY
        ).pack(anchor="w")
        ctk.CTkLabel(
            titles,
            text="What you copy while watching is on — stored on this PC, unencrypted.",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_SECONDARY,
        ).pack(anchor="w", pady=(2, 0))

        self.watch_switch = ctk.CTkSwitch(
            header,
            text="Watch clipboard",
            font=(FONT_SEMIBOLD, 12),
            command=self._toggle_watch,
            progress_color=ACCENT_START,
            button_color=TEXT_PRIMARY,
            button_hover_color=TEXT_PRIMARY,
            text_color=TEXT_SECONDARY,
        )
        self.watch_switch.pack(side="right", pady=(10, 0))

        # -- Toolbar --------------------------------------------------------
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=40, pady=(14, 0))

        self.search_entry = ctk.CTkEntry(
            toolbar,
            placeholder_text="Search clips …",
            height=40,
            width=300,
            corner_radius=12,
            fg_color=BG_ELEVATED,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.search_entry.pack(side="left")
        search = Debouncer(self, self._search_changed)
        for event in ("<KeyRelease>", "<<Paste>>", "<<Cut>>"):
            self.search_entry.bind(event, search)

        self.clear_btn = ctk.CTkButton(
            toolbar,
            text="Clear Unpinned",
            font=(FONT_SEMIBOLD, 12),
            fg_color="transparent",
            hover_color=ERR_TINT_HOVER,
            corner_radius=10,
            height=38,
            width=140,
            border_width=1,
            border_color=ERR_BORDER,
            text_color=STATUS_ERR,
            command=self._clear_unpinned,
        )
        self.clear_btn.pack(side="right")

        self.status_lbl = StatusLabel(self)
        self.status_lbl.pack(fill="x", padx=40, pady=(8, 0))

        # -- List -----------------------------------------------------------
        card = SectionCard(self)
        card.pack(fill="both", expand=True, padx=40, pady=(10, 28))

        self.list_frame = ctk.CTkScrollableFrame(
            card, fg_color="transparent", corner_radius=0
        )
        self.list_frame.pack(fill="both", expand=True, padx=8, pady=8)

        self.empty_lbl = ctk.CTkLabel(
            self.list_frame,
            text="Nothing captured yet — copy something and it lands here.",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_MUTED,
            wraplength=520,
            justify="left",
        )

        self.more_btn = ctk.CTkButton(
            self.list_frame,
            text="Show more",
            font=(FONT_SEMIBOLD, 12),
            fg_color="transparent",
            hover_color=BG_HOVER,
            border_width=1,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_SECONDARY,
            command=self._show_more,
        )

        # -- Watcher --------------------------------------------------------
        self._set_switch(self._settings.get_clipboard_enabled())
        if self._settings.get_clipboard_enabled():
            self._start_watcher()

        self.refresh()

    # -- watcher ------------------------------------------------------------

    def _set_switch(self, enabled: bool) -> None:
        self.watch_switch.select() if enabled else self.watch_switch.deselect()

    def _start_watcher(self) -> None:
        if self._watcher is not None and self._watcher.is_alive():
            return
        if win32_clipboard() is None:
            self.status_lbl.show(
                "Clipboard capture needs Windows — the rest of the app works.",
                STATUS_WARN,
            )
            self._set_switch(False)
            return
        self._watcher = ClipboardWatcher(on_text=self._queue_capture)
        self._watcher.start()

    def _stop_watcher(self) -> None:
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None

    def _toggle_watch(self) -> None:
        enabled = bool(self.watch_switch.get())
        self._settings.set_clipboard_enabled(enabled)
        try:
            self._settings.save()
        except OSError as exc:
            self.status_lbl.show(f"Could not save the watch setting: {exc}", STATUS_ERR)

        if enabled:
            self._start_watcher()
            if self._watcher is None:
                return  # not Windows; the message is already on screen
            self.refresh()
            self.status_lbl.show(
                "Watching. Items marked private by password managers are skipped.",
                STATUS_OK,
            )
            self._queue_capture(_read_current_clipboard())
        else:
            self._stop_watcher()
            self.refresh()
            self.status_lbl.show("Clipboard capture paused.", TEXT_MUTED)

    def _queue_capture(self, text: str | None) -> None:
        """Called from the watcher thread — never touch widgets here."""
        if not text:
            return
        self._dispatcher.post(self._store_clip, text)

    def _store_clip(self, text: str) -> None:
        added = self._db.add_clip(text)
        if added is not None and self.winfo_ismapped():
            self.refresh()

    # -- list ---------------------------------------------------------------

    def _search_changed(self) -> None:
        self._limit = PAGE_SIZE
        self.refresh()

    def _show_more(self) -> None:
        self._limit += PAGE_SIZE
        self.refresh()

    def _empty_text(self) -> str:
        if self.search_entry.get().strip():
            return "Nothing matches that search."
        if not self._settings.get_clipboard_enabled():
            return "Capture is off. Turn on “Watch clipboard” to keep what you copy."
        return "Nothing captured yet — copy something and it lands here."

    def refresh(self) -> None:
        for row in self._rows:
            row.destroy()
        self._rows.clear()
        self.empty_lbl.pack_forget()
        self.more_btn.pack_forget()

        query = self.search_entry.get().strip()
        clips = self._db.get_clips(query, limit=self._limit + 1)
        has_more = len(clips) > self._limit
        clips = clips[: self._limit]

        if not clips:
            self.empty_lbl.configure(text=self._empty_text())
            self.empty_lbl.pack(anchor="w", padx=12, pady=16)
            self._update_status()
            return

        for clip in clips:
            row = ClipRow(self.list_frame, clip, actions=self)
            row.pack(fill="x", padx=4, pady=3)
            self._rows.append(row)
        if has_more:
            self.more_btn.pack(pady=8)

        self._update_status()

    def _update_status(self) -> None:
        total = self._db.count_clips()
        pinned = self._db.count_clips(pinned_only=True)
        state = "watching" if self._settings.get_clipboard_enabled() else "paused"
        self.status_lbl.show(
            f"{total:,} clips stored  •  {pinned:,} pinned  •  capture {state}",
            TEXT_MUTED,
        )

    # -- actions used by rows ----------------------------------------------

    def toggle_pin(self, clip_id: int) -> None:
        self._db.toggle_clip_pin(clip_id)
        self.refresh()

    def copy(self, content: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(content)
        self.status_lbl.show("Copied back to the clipboard.", STATUS_OK)

    def save_to_vault(self, clip: dict) -> None:
        first_line = clip["content"].strip().splitlines()[0] if clip["content"].strip() else ""
        title = (first_line[:60] or "Clipboard note").strip()
        snippet_id = self._db.save_snippet(
            title=title,
            language="plaintext",
            content=clip["content"],
            summary="Saved from the clipboard history.",
        )
        self.status_lbl.show(f"Saved as snippet #{snippet_id} in The Vault.", STATUS_OK)
        analyze_snippet(
            self._db, self._worker, self._dispatcher, snippet_id, clip["content"],
            lambda _error: None,
        )

    def delete(self, clip: dict) -> None:
        if not messagebox.askyesno("Delete clip", "Delete this clipboard entry?"):
            return
        self._db.delete_clip(clip["id"])
        self.refresh()

    def _clear_unpinned(self) -> None:
        if not messagebox.askyesno(
            "Clear clips",
            "Delete every clip that is not pinned? Pinned clips are kept.",
        ):
            return
        removed = self._db.clear_unpinned_clips()
        self.refresh()
        self.status_lbl.show(f"Removed {removed:,} unpinned clips.", STATUS_OK)

    # -- lifecycle ----------------------------------------------------------

    def shutdown(self) -> None:
        self._stop_watcher()


def _read_current_clipboard() -> str | None:
    reader = win32_clipboard()
    return reader.read_text() if reader is not None else None
