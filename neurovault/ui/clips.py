"""Clips: clipboard history captured from the Win32 clipboard."""

from __future__ import annotations

import logging
import tkinter as tk
from datetime import datetime
from tkinter import font as tkfont
from tkinter import messagebox

import customtkinter as ctk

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
from ..widgets import SectionCard, StatusLabel, UiDispatcher

logger = logging.getLogger(__name__)

PREVIEW_CHARS = 110
MAX_CLIPS_SHOWN = 300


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

        self._full_preview = _preview(clip["content"])
        self._measure = tkfont.Font(family=FONT_FAMILY, size=13)
        self._preview_lbl = ctk.CTkLabel(
            body,
            text=self._full_preview,
            font=(FONT_FAMILY, 13),
            text_color=TEXT_PRIMARY,
            anchor="w",
        )
        self._preview_lbl.pack(side="left", fill="x", expand=True)
        self._preview_lbl.bind("<Configure>", self._fit_preview)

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

    def _fit_preview(self, event: tk.Event) -> None:
        available = max(event.width - 8, 20)
        text = self._full_preview
        if self._measure.measure(text) > available:
            while text and self._measure.measure(text + "…") > available:
                text = text[:-1]
            text = text.rstrip() + "…"
        if self._preview_lbl.cget("text") != text:
            self._preview_lbl.configure(text=text)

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

    def __init__(self, parent, db, settings_mgr, dispatcher: UiDispatcher):
        super().__init__(parent, fg_color=BG_BASE)
        self._db = db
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
            text="Everything you copy — pin the useful parts or promote them to snippets.",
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

        self.search_var = tk.StringVar()
        ctk.CTkEntry(
            toolbar,
            placeholder_text="Search clips …",
            textvariable=self.search_var,
            height=40,
            width=300,
            corner_radius=12,
            fg_color=BG_ELEVATED,
            border_width=1,
            border_color=BORDER_SUBTLE,
        ).pack(side="left")
        self.search_var.trace_add("write", lambda *_: self.refresh())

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
            self.status_lbl.show("Watching the clipboard.", STATUS_OK)
            self._queue_capture(_read_current_clipboard())
        else:
            self._stop_watcher()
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

    def refresh(self) -> None:
        for row in self._rows:
            row.destroy()
        self._rows.clear()
        self.empty_lbl.pack_forget()

        query = self.search_var.get().strip()
        clips = self._db.get_clips(query, limit=MAX_CLIPS_SHOWN)

        if not clips:
            self.empty_lbl.configure(
                text=(
                    "Nothing matches that search."
                    if query
                    else "Nothing captured yet — copy something and it lands here."
                )
            )
            self.empty_lbl.pack(anchor="w", padx=12, pady=16)
            self._update_status()
            return

        for clip in clips:
            row = ClipRow(self.list_frame, clip, actions=self)
            row.pack(fill="x", padx=4, pady=3)
            self._rows.append(row)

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
