"""Settings: LLM connection, generation parameters and app storage."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import tkinter as tk
from datetime import date
from tkinter import filedialog

import customtkinter as ctk

from .. import __version__, paths
from ..theme import (
    ACCENT_START,
    BG_BASE,
    BG_ELEVATED,
    BORDER_SUBTLE,
    FONT_FAMILY,
    FONT_SEMIBOLD,
    OK_BORDER,
    OK_TINT,
    OK_TINT_HOVER,
    STATUS_ERR,
    STATUS_OK,
    STATUS_WARN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from ..widgets import SectionCard, StatusLabel, UiDispatcher

logger = logging.getLogger(__name__)


class SettingsFrame(ctk.CTkFrame):
    """Edit connection and generation settings, stored as JSON."""

    def __init__(self, parent, db, worker, settings_mgr, dispatcher: UiDispatcher):
        super().__init__(parent, fg_color=BG_BASE)
        self._db = db
        self._worker = worker
        self._settings = settings_mgr
        self._dispatcher = dispatcher

        # -- Header ---------------------------------------------------------
        ctk.CTkLabel(
            self, text="Settings", font=(FONT_SEMIBOLD, 30), text_color=TEXT_PRIMARY
        ).pack(anchor="w", padx=40, pady=(32, 0))
        ctk.CTkLabel(
            self,
            text="Connection, generation parameters and local storage.",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_SECONDARY,
        ).pack(anchor="w", padx=40, pady=(2, 14))

        # -- Actions (always visible) --------------------------------------------------------
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(side="bottom", fill="x", padx=40, pady=(8, 20))

        self.test_btn = ctk.CTkButton(
            actions,
            text="Test Connection",
            font=(FONT_SEMIBOLD, 13),
            fg_color=ACCENT_START,
            hover_color="#05c090",
            corner_radius=12,
            height=44,
            width=170,
            text_color="#04140f",
            command=self._test_connection,
        )
        self.test_btn.pack(side="left")

        self.save_btn = ctk.CTkButton(
            actions,
            text="Save Settings",
            font=(FONT_SEMIBOLD, 13),
            fg_color=OK_TINT,
            hover_color=OK_TINT_HOVER,
            corner_radius=12,
            height=44,
            width=170,
            border_width=1,
            border_color=OK_BORDER,
            text_color=STATUS_OK,
            command=self._save,
        )
        self.save_btn.pack(side="left", padx=(12, 0))

        self.status_lbl = StatusLabel(actions)
        self.status_lbl.pack(side="left", fill="x", expand=True, padx=(16, 0))

        body = ctk.CTkScrollableFrame(self, fg_color="transparent", corner_radius=0)
        body.pack(fill="both", expand=True, padx=(30, 14))

        # -- LLM connection -------------------------------------------------
        llm_card = SectionCard(body, "LLM Connection")
        llm_card.pack(fill="x", padx=10, pady=(0, 12))

        ctk.CTkLabel(
            llm_card,
            text="OpenAI-compatible endpoint (LM Studio, llama.cpp, …)",
            font=(FONT_SEMIBOLD, 12),
            text_color=TEXT_SECONDARY,
        ).pack(anchor="w", padx=24, pady=(8, 4))

        self.endpoint_var = tk.StringVar(value=self._settings.get_endpoint())
        ctk.CTkEntry(
            llm_card,
            textvariable=self.endpoint_var,
            height=44,
            corner_radius=10,
            fg_color=BG_ELEVATED,
            border_width=1,
            border_color=BORDER_SUBTLE,
            placeholder_text="http://127.0.0.1:1234/v1",
        ).pack(fill="x", padx=24, pady=(0, 10))

        model_row = ctk.CTkFrame(llm_card, fg_color="transparent")
        model_row.pack(fill="x", padx=24, pady=(0, 14))
        ctk.CTkLabel(
            model_row,
            text="Model name (empty = the loaded model)",
            font=(FONT_SEMIBOLD, 12),
            text_color=TEXT_SECONDARY,
        ).pack(side="left", padx=(0, 12))
        self.model_var = tk.StringVar(value=self._settings.get_model())
        ctk.CTkEntry(
            model_row,
            textvariable=self.model_var,
            height=34,
            corner_radius=10,
            fg_color=BG_ELEVATED,
            border_width=1,
            border_color=BORDER_SUBTLE,
        ).pack(side="left", fill="x", expand=True)

        # -- AI parameters --------------------------------------------------
        ai_card = SectionCard(body, "AI Parameters")
        ai_card.pack(fill="x", padx=10, pady=(0, 12))

        row = ctk.CTkFrame(ai_card, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=(8, 10))

        self.temp_entry, self.temp_var = self._number_field(
            row, "Temperature", str(self._settings.get_temperature()), "0.0 – 2.0"
        )
        self.tokens_entry, self.tokens_var = self._number_field(
            row, "Max tokens", str(self._settings.get_max_tokens()), "64 – 8192", padx=16
        )
        self.timeout_entry, self.timeout_var = self._number_field(
            row, "Timeout (s)", str(self._settings.get_request_timeout()), "5 – 600", padx=16
        )

        history_row = ctk.CTkFrame(ai_card, fg_color="transparent")
        history_row.pack(fill="x", padx=24, pady=(0, 12))
        self.history_entry, self.history_var = self._number_field(
            history_row,
            "Chat history limit (messages sent as context)",
            str(self._settings.get_chat_history_limit()),
            "1 – 500",
            expand=False,
            width=220,
        )

        # -- Storage --------------------------------------------------------
        storage = SectionCard(body, "Local Storage")
        storage.pack(fill="x", padx=10, pady=(0, 12))

        ctk.CTkLabel(
            storage,
            text=f"Database: {paths.db_path()}",
            font=(FONT_FAMILY, 11),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(fill="x", padx=24, pady=(8, 2))
        ctk.CTkLabel(
            storage,
            text=f"Settings: {paths.settings_path()}",
            font=(FONT_FAMILY, 11),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(fill="x", padx=24, pady=(0, 2))
        ctk.CTkLabel(
            storage,
            text=f"NeuroVault Pro v{__version__}",
            font=(FONT_FAMILY, 11),
            text_color=TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", padx=24, pady=(0, 6))

        storage_row = ctk.CTkFrame(storage, fg_color="transparent")
        storage_row.pack(fill="x", padx=24, pady=(0, 14))
        for text, command in (
            ("Open Data Folder", self._open_data_folder),
            ("Back Up Database", self._backup),
            ("Export as JSON", self._export),
        ):
            ctk.CTkButton(
                storage_row,
                text=text,
                font=(FONT_SEMIBOLD, 12),
                fg_color="transparent",
                hover_color=BG_ELEVATED,
                corner_radius=10,
                height=38,
                width=150,
                border_width=1,
                border_color=BORDER_SUBTLE,
                text_color=TEXT_SECONDARY,
                command=command,
            ).pack(side="left", padx=(0, 10))

    # -- helpers ------------------------------------------------------------

    def _number_field(
        self,
        parent,
        label: str,
        value: str,
        placeholder: str,
        padx: int = 0,
        expand: bool = True,
        width: int | None = None,
    ) -> tuple[ctk.CTkEntry, tk.StringVar]:
        wrapper = ctk.CTkFrame(parent, fg_color="transparent")
        wrapper.pack(
            side="left",
            fill="x" if expand else None,
            expand=expand,
            padx=(padx, 0),
        )
        ctk.CTkLabel(
            wrapper,
            text=label,
            font=(FONT_SEMIBOLD, 12),
            text_color=TEXT_SECONDARY,
            anchor="w",
        ).pack(anchor="w")
        var = tk.StringVar(value=value)
        entry = ctk.CTkEntry(
            wrapper,
            textvariable=var,
            height=38,
            width=width or 120,
            corner_radius=10,
            fg_color=BG_ELEVATED,
            border_width=1,
            border_color=BORDER_SUBTLE,
            placeholder_text=placeholder,
        )
        entry.pack(fill="x" if expand else None, anchor="w", pady=(4, 0))
        return entry, var

    def _read_int(self, var: tk.StringVar, label: str) -> int:
        try:
            return int(float(var.get().strip()))
        except (ValueError, OverflowError, tk.TclError) as exc:
            raise ValueError(f"{label} must be a number.") from exc

    def _read_float(self, var: tk.StringVar, label: str) -> float:
        try:
            return float(var.get().strip())
        except (ValueError, tk.TclError) as exc:
            raise ValueError(f"{label} must be a number.") from exc

    # -- actions ------------------------------------------------------------

    def _test_connection(self) -> None:
        endpoint = self.endpoint_var.get().strip()
        if not endpoint:
            self.status_lbl.show("Enter an endpoint URL first.", STATUS_ERR)
            return

        self.test_btn.configure(state="disabled", text="Testing…")
        self.status_lbl.show("Connecting…", STATUS_WARN)

        def probe() -> None:
            from ..llm import LlmClient

            ok = LlmClient(endpoint).ping(timeout=5)
            self._dispatcher.post(self._show_test_result, ok)

        threading.Thread(target=probe, daemon=True, name="LlmTest").start()

    def _show_test_result(self, ok: bool) -> None:
        self.test_btn.configure(state="normal", text="Test Connection")
        if ok:
            self.status_lbl.show("Connection successful — the model is reachable.", STATUS_OK)
        else:
            self.status_lbl.show(
                "Connection failed. Check the URL and that LM Studio is running.",
                STATUS_ERR,
            )

    def _save(self) -> None:
        endpoint = self.endpoint_var.get().strip()
        if not endpoint:
            self.status_lbl.show("Endpoint cannot be empty.", STATUS_ERR)
            return

        try:
            temperature = self._read_float(self.temp_var, "Temperature")
            max_tokens = self._read_int(self.tokens_var, "Max tokens")
            timeout = self._read_int(self.timeout_var, "Timeout")
            history_limit = self._read_int(self.history_var, "History limit")
        except ValueError as exc:
            self.status_lbl.show(str(exc), STATUS_ERR)
            return

        self._settings.set_llm_endpoint(endpoint)
        self._settings.set_model(self.model_var.get())
        self._settings.set_temperature(temperature)
        self._settings.set_max_tokens(max_tokens)
        self._settings.set_request_timeout(timeout)
        self._settings.set_chat_history_limit(history_limit)

        try:
            self._settings.save()
        except OSError as exc:
            self.status_lbl.show(f"Could not write settings: {exc}", STATUS_ERR)
            return

        # Reflect the clamped values back into the form.
        self.endpoint_var.set(self._settings.get_endpoint())
        self.temp_var.set(str(self._settings.get_temperature()))
        self.tokens_var.set(str(self._settings.get_max_tokens()))
        self.timeout_var.set(str(self._settings.get_request_timeout()))
        self.history_var.set(str(self._settings.get_chat_history_limit()))

        self.status_lbl.show(f"Settings saved to {self._settings.path}", STATUS_OK)

    def _backup(self) -> None:
        target = filedialog.asksaveasfilename(
            title="Back up the database",
            defaultextension=".db",
            initialfile=f"neurovault-{date.today():%Y-%m-%d}.db",
            filetypes=[("SQLite database", "*.db")],
        )
        if target:
            self._run_storage(lambda: f"Backup saved to {self._db.backup(target)}")

    def _export(self) -> None:
        target = filedialog.asksaveasfilename(
            title="Export snippets",
            defaultextension=".json",
            initialfile=f"neurovault-{date.today():%Y-%m-%d}.json",
            filetypes=[("JSON", "*.json")],
        )
        if target:
            self._run_storage(
                lambda: f"{self._db.export_json(target)} snippets exported to {target}"
            )

    def _run_storage(self, action) -> None:
        try:
            self.status_lbl.show(action(), STATUS_OK)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.status_lbl.show(f"Could not write the file: {exc}", STATUS_ERR)

    def _open_data_folder(self) -> None:
        target = paths.data_dir()
        try:
            target.mkdir(parents=True, exist_ok=True)
            os.startfile(str(target))  # type: ignore[attr-defined]  # Windows only
            self.status_lbl.show(f"Opened {target}", TEXT_MUTED)
        except (OSError, AttributeError) as exc:
            self.status_lbl.show(f"Could not open {target}: {exc}", STATUS_ERR)
