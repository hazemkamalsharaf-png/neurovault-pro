"""Main window: sidebar navigation over the four pages."""

from __future__ import annotations

import logging
import tkinter as tk
from typing import Optional

import customtkinter as ctk

from .. import __version__, paths
from ..theme import (
    ACCENT_BORDER,
    ACCENT_START,
    ACCENT_TINT_1,
    ACCENT_TINT_2,
    BG_BASE,
    BG_HOVER,
    BG_SURFACE,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    SIDEBAR_WIDTH,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    WINDOW_DEFAULT_SIZE,
    WINDOW_MIN_SIZE,
)
from ..widgets import UiDispatcher
from .chat import ChatFrame
from .clips import ClipsFrame
from .dashboard import DashboardFrame
from .settings_page import SettingsFrame
from .vault import VaultFrame

logger = logging.getLogger(__name__)

NAV_ITEMS = [
    ("Dashboard", "▦"),
    ("The Vault", "▤"),
    ("Clips", "▥"),
    ("AI Chat", "◆"),
    ("Settings", "⚙"),
]


class NeuroVaultApp(ctk.CTk):
    """Top-level window that wires the database, worker and pages together."""

    def __init__(
        self,
        db,
        worker,
        settings_mgr,
    ):
        super().__init__()

        self._db = db
        self._worker = worker
        self._settings = settings_mgr
        self.dispatcher = UiDispatcher(self)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("NeuroVault Pro")
        self.geometry(WINDOW_DEFAULT_SIZE)
        self.minsize(*WINDOW_MIN_SIZE)
        self.configure(fg_color=BG_BASE)
        self._apply_icon()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # -- Layout ---------------------------------------------------------
        shell = ctk.CTkFrame(self, fg_color=BG_BASE)
        shell.pack(fill="both", expand=True)

        sidebar = ctk.CTkFrame(shell, width=SIDEBAR_WIDTH, fg_color=BG_SURFACE, corner_radius=0)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        ctk.CTkFrame(sidebar, width=3, fg_color=ACCENT_START).pack(side="left", fill="y")

        body = ctk.CTkFrame(sidebar, fg_color="transparent")
        body.pack(side="left", fill="both", expand=True)

        self._build_brand(body)
        self._build_nav(body)

        ctk.CTkLabel(
            body,
            text=f"v{__version__}",
            font=(FONT_FAMILY, 10),
            text_color=TEXT_MUTED,
        ).pack(side="bottom", pady=(0, 18))

        self._content = ctk.CTkFrame(shell, fg_color=BG_BASE)
        self._content.pack(side="left", fill="both", expand=True)

        self._pages = {
            0: DashboardFrame(self._content, db, worker, self.dispatcher),
            1: VaultFrame(self._content, db, self.dispatcher),
            2: ClipsFrame(self._content, db, settings_mgr, self.dispatcher),
            3: ChatFrame(self._content, db, worker, settings_mgr, self.dispatcher),
            4: SettingsFrame(self._content, db, worker, settings_mgr, self.dispatcher),
        }
        self._current_index = 0
        self._pages[0].pack(fill="both", expand=True)
        self._set_active_nav(0)

        for index in range(len(NAV_ITEMS)):
            self.bind(f"<Control-Key-{index + 1}>", lambda _e, i=index: self.show_page(i))

    # -- sidebar ------------------------------------------------------------

    def _build_brand(self, parent) -> None:
        area = ctk.CTkFrame(parent, fg_color="transparent")
        area.pack(fill="x", pady=(26, 20))

        circle = ctk.CTkFrame(
            area, width=46, height=46, corner_radius=23, fg_color=ACCENT_TINT_1
        )
        circle.pack(side="left", padx=(18, 12))
        circle.pack_propagate(False)
        ctk.CTkLabel(
            circle, text="N", font=(FONT_SEMIBOLD, 20), text_color=ACCENT_START
        ).pack(expand=True)

        ctk.CTkLabel(
            area, text="NeuroVault", font=(FONT_SEMIBOLD, 17), text_color=TEXT_PRIMARY
        ).pack(side="left")
        ctk.CTkLabel(
            area, text="Pro", font=(FONT_FAMILY, 11), text_color=ACCENT_START
        ).pack(side="left", padx=(4, 0), pady=(2, 0))

    def _build_nav(self, parent) -> None:
        container = ctk.CTkFrame(parent, fg_color="transparent")
        container.pack(fill="x", padx=12, pady=(4, 0))

        self._nav_buttons: list[ctk.CTkButton] = []
        for index, (label, glyph) in enumerate(NAV_ITEMS):
            button = ctk.CTkButton(
                container,
                text=f"  {glyph}   {label}",
                font=(FONT_SEMIBOLD, 14),
                height=44,
                corner_radius=12,
                anchor="w",
                fg_color="transparent",
                hover_color=BG_HOVER,
                border_width=0,
                text_color=TEXT_SECONDARY,
                command=lambda i=index: self.show_page(i),
            )
            button.pack(fill="x", pady=3)
            self._nav_buttons.append(button)

    # -- navigation ---------------------------------------------------------

    def show_page(self, index: int) -> None:
        if index not in self._pages or index == self._current_index:
            return
        self._pages[self._current_index].pack_forget()
        self._pages[index].pack(fill="both", expand=True)
        self._current_index = index
        self._set_active_nav(index)

        page = self._pages[index]
        if index in (0, 1, 2) and hasattr(page, "refresh"):
            page.refresh()  # type: ignore[attr-defined]
        if index == 3 and hasattr(page, "check_status"):
            page.check_status()  # type: ignore[attr-defined]

    def _set_active_nav(self, index: int) -> None:
        for position, button in enumerate(self._nav_buttons):
            if position == index:
                button.configure(
                    fg_color=ACCENT_TINT_1,
                    hover_color=ACCENT_TINT_2,
                    text_color=ACCENT_START,
                    border_width=1,
                    border_color=ACCENT_BORDER,
                )
            else:
                button.configure(
                    fg_color="transparent",
                    hover_color=BG_HOVER,
                    text_color=TEXT_SECONDARY,
                    border_width=0,
                )

    # -- window -------------------------------------------------------------

    def _apply_icon(self) -> None:
        icon = paths.icon_path()
        if icon.exists():
            try:
                self.iconbitmap(str(icon))
            except tk.TclError:
                logger.debug("Could not apply window icon %s", icon)

    def _on_close(self) -> None:
        logger.info("Shutting down.")
        self.dispatcher.close()
        clips = self._pages.get(2)
        if clips is not None and hasattr(clips, "shutdown"):
            clips.shutdown()  # type: ignore[attr-defined]
        try:
            self._worker.stop()
        finally:
            self.destroy()
