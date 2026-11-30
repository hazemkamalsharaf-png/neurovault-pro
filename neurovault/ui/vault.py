"""The Vault: browse, search, inspect and import snippets."""

from __future__ import annotations

import logging
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Optional

import customtkinter as ctk

from ..theme import (
    ACCENT_BORDER,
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
    MONO_FAMILY,
    STATUS_ERR,
    STATUS_OK,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from ..widgets import SectionCard, SnippetRow, StatusLabel, TagBadge

logger = logging.getLogger(__name__)

IMPORT_FILETYPES = [
    ("Supported files", "*.txt *.md *.pdf *.docx"),
    ("PDF documents", "*.pdf"),
    ("Word documents", "*.docx"),
    ("Markdown", "*.md"),
    ("Text", "*.txt"),
    ("All files", "*.*"),
]


def _format_timestamp(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return value or "—"


class VaultFrame(ctk.CTkFrame):
    """Two-pane browser: snippet list on the left, details on the right."""

    def __init__(self, parent, db, dispatcher):
        super().__init__(parent, fg_color=BG_BASE)
        self._db = db
        self._dispatcher = dispatcher
        self._selected_id: Optional[int] = None
        self._rows: dict[int, SnippetRow] = {}

        # -- Header ---------------------------------------------------------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=40, pady=(32, 0))

        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", anchor="n")
        ctk.CTkLabel(
            titles, text="The Vault", font=(FONT_SEMIBOLD, 30), text_color=TEXT_PRIMARY
        ).pack(anchor="w")
        ctk.CTkLabel(
            titles,
            text="Everything you saved — searchable and tagged.",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_SECONDARY,
        ).pack(anchor="w", pady=(2, 0))

        self.search_var = tk.StringVar()
        ctk.CTkEntry(
            header,
            placeholder_text="Search snippets …",
            textvariable=self.search_var,
            height=42,
            width=240,
            corner_radius=12,
            fg_color=BG_ELEVATED,
            border_width=1,
            border_color=BORDER_SUBTLE,
        ).pack(side="right", padx=(0, 8))
        self.search_var.trace_add("write", lambda *_: self.refresh())

        ctk.CTkButton(
            header,
            text="+ Import File",
            font=(FONT_SEMIBOLD, 13),
            fg_color="transparent",
            hover_color=BG_HOVER,
            corner_radius=12,
            height=42,
            width=140,
            border_width=1,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_SECONDARY,
            command=self._import_file,
        ).pack(side="right")

        self.status_lbl = StatusLabel(self)
        self.status_lbl.pack(fill="x", padx=40, pady=(8, 0))

        # -- Split panes ----------------------------------------------------
        split = ctk.CTkFrame(self, fg_color="transparent")
        split.pack(fill="both", expand=True, padx=40, pady=(10, 28))

        list_card = SectionCard(split)
        list_card.pack(side="left", fill="both", expand=True, padx=(0, 10))

        self.list_frame = ctk.CTkScrollableFrame(
            list_card, fg_color="transparent", corner_radius=0
        )
        self.list_frame.pack(fill="both", expand=True, padx=8, pady=8)

        self.empty_lbl = ctk.CTkLabel(
            self.list_frame,
            text="No snippets yet — save one from the Dashboard or import a file.",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_MUTED,
            wraplength=420,
            justify="left",
        )

        # -- Details --------------------------------------------------------
        detail = SectionCard(split, title="Details")
        detail.configure(width=400)
        detail.pack(side="right", fill="y", padx=(10, 0))
        detail.pack_propagate(False)

        self.detail_title = ctk.CTkLabel(
            detail,
            text="Select a snippet",
            font=(FONT_SEMIBOLD, 18),
            text_color=TEXT_PRIMARY,
            anchor="w",
            wraplength=400,
            justify="left",
        )
        self.detail_title.pack(fill="x", padx=24, pady=(6, 2))

        self.detail_meta = ctk.CTkLabel(
            detail, text="", font=(FONT_FAMILY, 11), text_color=TEXT_SECONDARY, anchor="w"
        )
        self.detail_meta.pack(fill="x", padx=24)

        self.tags_frame = ctk.CTkFrame(detail, fg_color="transparent")
        self.tags_frame.pack(fill="x", padx=24, pady=(8, 6))

        self.detail_summary = ctk.CTkTextbox(
            detail,
            height=96,
            wrap="word",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_PRIMARY,
            fg_color=BG_ELEVATED,
            corner_radius=10,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.detail_summary.pack(fill="x", padx=24, pady=(0, 8))
        self.detail_summary.configure(state="disabled")

        self.detail_content = ctk.CTkTextbox(
            detail,
            height=180,
            wrap="none",
            font=(MONO_FAMILY, 11),
            text_color=TEXT_PRIMARY,
            fg_color=BG_ELEVATED,
            corner_radius=10,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.detail_content.pack(fill="both", expand=True, padx=24, pady=(0, 10))

        self.delete_btn = ctk.CTkButton(
            detail,
            text="Delete Snippet",
            font=(FONT_SEMIBOLD, 12),
            fg_color=ERR_TINT,
            hover_color=ERR_TINT_HOVER,
            corner_radius=10,
            height=38,
            border_width=1,
            border_color=ERR_BORDER,
            text_color=STATUS_ERR,
            command=self._delete_selected,
            state="disabled",
        )
        self.delete_btn.pack(pady=(0, 16))

        self.refresh()

    # -- list ---------------------------------------------------------------

    def refresh(self) -> None:
        """Rebuild the snippet list from the database."""
        for row in self._rows.values():
            row.destroy()
        self._rows.clear()
        self.empty_lbl.pack_forget()

        query = self.search_var.get().strip()
        snippets = (
            self._db.search_snippets(query, match="all")
            if query
            else self._db.get_all_snippets()
        )

        if not snippets:
            message = (
                "Nothing matches that search."
                if query
                else "No snippets yet — save one from the Dashboard or import a file."
            )
            self.empty_lbl.configure(text=message)
            self.empty_lbl.pack(anchor="w", padx=12, pady=16)
            if self._selected_id is not None:
                self._clear_detail()
            return

        for snippet in snippets:
            row = SnippetRow(
                self.list_frame,
                snippet_id=snippet["id"],
                title=snippet["title"],
                meta=f"{snippet['language']}  •  {_format_timestamp(snippet['created_at'])}",
                on_select=self.select_snippet,
            )
            row.pack(fill="x", padx=4, pady=3)
            self._rows[snippet["id"]] = row

        if self._selected_id in self._rows:
            self._rows[self._selected_id].set_selected(True)

    def select_snippet(self, snippet_id: int) -> None:
        snippet = self._db.get_snippet(snippet_id)
        if snippet is None:
            self.refresh()
            return
        self._selected_id = snippet_id

        for row_id, row in self._rows.items():
            row.set_selected(row_id == snippet_id)

        self.detail_title.configure(text=snippet["title"])
        self.detail_meta.configure(
            text=f"{snippet['language']}  •  saved {_format_timestamp(snippet['created_at'])}"
        )

        self._set_text(self.detail_summary, snippet.get("summary") or "No summary yet.")
        self._set_text(self.detail_content, snippet.get("content") or "")

        for child in self.tags_frame.winfo_children():
            child.destroy()
        tags = self._db.get_tags_for_snippet(snippet_id)
        if tags:
            for tag in tags:
                TagBadge(self.tags_frame, text=tag).pack(side="left", padx=(0, 6))
        else:
            ctk.CTkLabel(
                self.tags_frame,
                text="No tags yet — the model adds them after saving.",
                font=(FONT_FAMILY, 11),
                text_color=TEXT_MUTED,
            ).pack(anchor="w")

        self.delete_btn.configure(state="normal")

    def _clear_detail(self) -> None:
        self._selected_id = None
        self.detail_title.configure(text="Select a snippet")
        self.detail_meta.configure(text="")
        self._set_text(self.detail_summary, "")
        self._set_text(self.detail_content, "")
        for child in self.tags_frame.winfo_children():
            child.destroy()
        self.delete_btn.configure(state="disabled")

    @staticmethod
    def _set_text(box: ctk.CTkTextbox, text: str) -> None:
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled")

    # -- import -------------------------------------------------------------

    def _import_file(self) -> None:
        path = filedialog.askopenfilename(title="Import file", filetypes=IMPORT_FILETYPES)
        if not path:
            return
        file_path = Path(path)

        try:
            text = self._extract_text(file_path)
        except Exception as exc:  # noqa: BLE001 — surface every failure to the user
            logger.warning("Import failed for %s: %s", file_path, exc)
            self.status_lbl.show(f"Could not import {file_path.name}: {exc}", STATUS_ERR)
            return

        if not text.strip():
            self.status_lbl.show(f"{file_path.name} contains no readable text.", STATUS_ERR)
            return

        snippet_id = self._db.save_snippet(
            title=file_path.stem,
            language=file_path.suffix.lstrip(".") or "plaintext",
            content=text,
            summary=f"Imported from {file_path.name}",
        )
        self.refresh()
        self.select_snippet(snippet_id)
        self.status_lbl.show(
            f"Imported {file_path.name} — {len(text):,} characters saved.",
            STATUS_OK,
        )

    @staticmethod
    def _extract_text(file_path: Path) -> str:
        suffix = file_path.suffix.lower()

        if suffix in (".txt", ".md"):
            return file_path.read_text(encoding="utf-8", errors="replace")

        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError as exc:
                raise RuntimeError("pypdf is not installed (pip install pypdf)") from exc
            reader = PdfReader(str(file_path))
            return "\n\n".join(page.extract_text() or "" for page in reader.pages)

        if suffix == ".docx":
            try:
                from docx import Document
            except ImportError as exc:
                raise RuntimeError(
                    "python-docx is not installed (pip install python-docx)"
                ) from exc
            document = Document(str(file_path))
            return "\n".join(p.text for p in document.paragraphs if p.text.strip())

        raise RuntimeError(f"unsupported file type '{suffix or 'unknown'}'")

    # -- delete -------------------------------------------------------------

    def _delete_selected(self) -> None:
        if self._selected_id is None:
            return
        snippet = self._db.get_snippet(self._selected_id)
        name = snippet["title"] if snippet else "this snippet"
        if not messagebox.askyesno("Delete snippet", f"Delete “{name}” permanently?"):
            return
        self._db.delete_snippet(self._selected_id)
        self._clear_detail()
        self.refresh()
        self.status_lbl.show(f"Deleted “{name}”.", STATUS_OK)

    # -- public API ---------------------------------------------------------

    def select_first(self) -> None:
        if self._rows and self._selected_id is None:
            self.select_snippet(next(iter(self._rows)))
