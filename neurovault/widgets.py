"""Reusable widgets and the thread-to-UI dispatcher."""

from __future__ import annotations

import logging
import queue
import tkinter as tk
from tkinter import font as tkfont
from typing import Callable

import customtkinter as ctk

from .theme import (
    ACCENT_BORDER,
    ACCENT_START,
    ACCENT_TINT_1,
    BG_ELEVATED,
    BG_SURFACE,
    BORDER_SUBTLE,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)

logger = logging.getLogger(__name__)

SELECTED_BG = "#12241f"


class UiDispatcher:
    """Marshals callables from worker threads onto the Tk main loop.

    Tkinter widgets may only be touched from the thread that created them.
    Worker callbacks therefore post work here and this object drains the queue
    from a periodic ``after`` callback on the UI thread.
    """

    def __init__(self, widget: tk.Misc, interval_ms: int = 30):
        self._widget = widget
        self._queue: queue.Queue[tuple[Callable, tuple]] = queue.Queue()
        self._interval = interval_ms
        self._closed = False
        self._after_id: str | None = None
        self._after_id = self._widget.after(self._interval, self._drain)

    def post(self, func: Callable, *args) -> None:
        if not self._closed:
            self._queue.put((func, args))

    def close(self) -> None:
        self._closed = True
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _drain(self) -> None:
        self._after_id = None
        if self._closed:
            return
        try:
            while True:
                func, args = self._queue.get_nowait()
                try:
                    func(*args)
                except Exception:  # noqa: BLE001 — one bad callback must not stall the rest
                    logger.exception("UI callback failed")
        except queue.Empty:
            pass
        if not self._closed:
            self._after_id = self._widget.after(self._interval, self._drain)


class GlowBadge(ctk.CTkFrame):
    """Pill badge with a coloured status dot."""

    def __init__(self, parent, text: str, color: str, **kwargs):
        super().__init__(parent, fg_color="transparent", corner_radius=20, **kwargs)
        self._dot = ctk.CTkFrame(self, width=10, height=10, corner_radius=5, fg_color=color)
        self._dot.pack(side="left", padx=(6, 8), pady=4)
        self._label = ctk.CTkLabel(self, text=text, font=(FONT_FAMILY, 11), text_color=color)
        self._label.pack(side="left", pady=3)

    def set_status(self, text: str, color: str) -> None:
        self._dot.configure(fg_color=color)
        self._label.configure(text=text, text_color=color)


class TagBadge(ctk.CTkFrame):
    """Small pill showing ``#tag``."""

    def __init__(self, parent, text: str, **kwargs):
        super().__init__(
            parent,
            fg_color=ACCENT_TINT_1,
            corner_radius=12,
            border_width=1,
            border_color=ACCENT_BORDER,
            **kwargs,
        )
        ctk.CTkLabel(
            self,
            text=f"#{text}",
            font=(FONT_SEMIBOLD, 10),
            text_color=ACCENT_START,
        ).pack(side="left", padx=(8, 6), pady=3)


class SectionCard(ctk.CTkFrame):
    """Surface panel with an optional title and hairline divider."""

    def __init__(self, parent, title: str | None = None, **kwargs):
        corner = kwargs.pop("corner_radius", 16)
        super().__init__(
            parent,
            fg_color=BG_SURFACE,
            corner_radius=corner,
            border_width=1,
            border_color=BORDER_SUBTLE,
            **kwargs,
        )
        if title:
            header = ctk.CTkFrame(self, fg_color="transparent")
            header.pack(fill="x", padx=24, pady=(18, 10))
            ctk.CTkLabel(
                header, text=title, font=(FONT_SEMIBOLD, 15), text_color=TEXT_PRIMARY
            ).pack(anchor="w")
            ctk.CTkFrame(header, fg_color=ACCENT_BORDER, height=2).pack(
                fill="x", pady=(6, 0)
            )


def ellipsize(text: str, width: int, measure: Callable[[str], int]) -> str:
    """Longest prefix of *text* that fits *width*, with an ellipsis if cut."""
    if measure(text) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if measure(text[:middle].rstrip() + "…") <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "…"


class EllipsisLabel(tk.Label):
    """One-line label that shortens its text to the width it is given.

    It always *requests* one character, so changing the text never changes the
    layout.  (A normal label asks for new space on every change, which moves
    the scrollbar, which resizes the label again: long lists froze.)
    """

    def __init__(self, parent, text: str, family: str, size: int, color: str, background: str):
        scaling = ctk.ScalingTracker.get_widget_scaling(parent)
        self._font = tkfont.Font(family=family, size=-round(size * scaling))
        super().__init__(
            parent, text="", width=1, anchor="w", font=self._font, fg=color, bg=background,
            bd=0, highlightthickness=0,
        )
        self.full_text = text
        self._fitted_width = -1
        self.bind("<Configure>", self._fit)

    def _fit(self, event: tk.Event) -> None:
        if event.width == self._fitted_width:
            return
        self._fitted_width = event.width
        self.configure(text=ellipsize(self.full_text, event.width - 4, self._font.measure))


class SnippetRow(ctk.CTkFrame):
    """Clickable row in the vault list."""

    def __init__(
        self,
        parent,
        snippet_id: int,
        title: str,
        meta: str,
        on_select: Callable[[int], None],
        **kwargs,
    ):
        super().__init__(parent, fg_color=BG_ELEVATED, corner_radius=10, **kwargs)
        self.snippet_id = snippet_id
        self._on_select = on_select
        self._selected = False

        self._title = EllipsisLabel(
            self, title, FONT_SEMIBOLD, 13, TEXT_PRIMARY, BG_ELEVATED
        )
        self._title.pack(fill="x", padx=14, pady=(9, 0))
        self._meta = ctk.CTkLabel(
            self, text=meta, font=(FONT_FAMILY, 11), text_color=TEXT_SECONDARY, anchor="w"
        )
        self._meta.pack(fill="x", padx=14, pady=(1, 9))

        for widget in (self, self._title, self._meta):
            widget.bind("<Button-1>", self._handle_click)

    def _handle_click(self, _event: tk.Event | None = None) -> None:
        self._on_select(self.snippet_id)

    def set_selected(self, selected: bool) -> None:
        if selected == self._selected:
            return
        self._selected = selected
        self.configure(
            fg_color=SELECTED_BG if selected else BG_ELEVATED,
            border_width=1 if selected else 0,
            border_color=ACCENT_BORDER,
        )
        self._title.configure(
            fg=ACCENT_START if selected else TEXT_PRIMARY,
            bg=SELECTED_BG if selected else BG_ELEVATED,
        )


class Debouncer:
    """Runs a callback once typing has paused."""

    def __init__(self, widget: tk.Misc, callback: Callable[[], None], delay_ms: int = 200):
        self._widget = widget
        self._callback = callback
        self._delay = delay_ms
        self._job: str | None = None

    def __call__(self, *_args) -> None:
        if self._job is not None:
            self._widget.after_cancel(self._job)
        self._job = self._widget.after(self._delay, self._fire)

    def _fire(self) -> None:
        self._job = None
        self._callback()


class StatusLabel(ctk.CTkLabel):
    """Small label used for inline feedback messages."""

    def __init__(self, parent, **kwargs):
        super().__init__(
            parent,
            text="",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            **kwargs,
        )

    def show(self, message: str, color: str = TEXT_MUTED) -> None:
        self.configure(text=message, text_color=color)
