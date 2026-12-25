"""The Vault: browse, search, inspect and import snippets."""

from __future__ import annotations

import logging
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Optional

import customtkinter as ctk

from ..analysis import analyze_snippet
from ..languages import LANGUAGES, TEXT_EXTENSIONS, language_for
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
    MONO_FAMILY,
    STATUS_ERR,
    STATUS_OK,
    STATUS_WARN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from ..widgets import Debouncer, SectionCard, SnippetRow, StatusLabel, TagBadge

logger = logging.getLogger(__name__)

PAGE_SIZE = 60

_CODE_PATTERNS = " ".join(f"*{suffix}" for suffix in TEXT_EXTENSIONS)

IMPORT_FILETYPES = [
    ("Supported files", f"*.pdf *.docx {_CODE_PATTERNS}"),
    ("Code and text", _CODE_PATTERNS),
    ("PDF documents", "*.pdf"),
    ("Word documents", "*.docx"),
    ("All files", "*.*"),
]


def _format_timestamp(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return value or "—"


class VaultFrame(ctk.CTkFrame):
    """Two-pane browser: snippet list on the left, details on the right."""

    def __init__(self, parent, db, worker, dispatcher):
        super().__init__(parent, fg_color=BG_BASE)
        self._db = db
        self._worker = worker
        self._limit = PAGE_SIZE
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

        self.search_entry = ctk.CTkEntry(
            header,
            placeholder_text="Search snippets …",
            height=42,
            width=240,
            corner_radius=12,
            fg_color=BG_ELEVATED,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.search_entry.pack(side="right", padx=(10, 0))
        search = Debouncer(self, self._search_changed)
        for event in ("<KeyRelease>", "<<Paste>>", "<<Cut>>"):
            self.search_entry.bind(event, search)

        self.import_btn = ctk.CTkButton(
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
        )
        self.import_btn.pack(side="right")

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
            wraplength=345,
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

        buttons = ctk.CTkFrame(detail, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=24, pady=(0, 16))
        self.edit_btn = self._detail_button(buttons, "Edit", self._edit_selected)
        self.analyze_btn = self._detail_button(buttons, "Re-analyse", self._analyze_selected)
        self.delete_btn = ctk.CTkButton(
            buttons,
            text="Delete",
            width=96,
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
        self.delete_btn.pack(side="right")
        # Packed last so that a small window shrinks this box, not the buttons.
        self.detail_content.pack(fill="both", expand=True, padx=24, pady=(0, 10))

        self.refresh()

    # -- list ---------------------------------------------------------------

    @staticmethod
    def _detail_button(parent, text: str, command) -> ctk.CTkButton:
        button = ctk.CTkButton(
            parent,
            text=text,
            font=(FONT_SEMIBOLD, 12),
            fg_color="transparent",
            hover_color=BG_HOVER,
            corner_radius=10,
            height=38,
            width=96,
            border_width=1,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_SECONDARY,
            command=command,
            state="disabled",
        )
        button.pack(side="left", padx=(0, 8))
        return button

    def _search_changed(self) -> None:
        self._limit = PAGE_SIZE
        self.refresh()

    def _show_more(self) -> None:
        self._limit += PAGE_SIZE
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the snippet list from the database."""
        for row in self._rows.values():
            row.destroy()
        self._rows.clear()
        self.empty_lbl.pack_forget()
        self.more_btn.pack_forget()

        query = self.search_entry.get().strip()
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

        for snippet in snippets[: self._limit]:
            row = SnippetRow(
                self.list_frame,
                snippet_id=snippet["id"],
                title=snippet["title"],
                meta=f"{snippet['language']}  •  {_format_timestamp(snippet['created_at'])}",
                on_select=self.select_snippet,
            )
            row.pack(fill="x", padx=4, pady=3)
            self._rows[snippet["id"]] = row
        if len(snippets) > self._limit:
            self.more_btn.configure(
                text=f"Show more ({len(snippets) - self._limit} left)"
            )
            self.more_btn.pack(pady=8)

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

        self._set_detail_buttons("normal")

    def _clear_detail(self) -> None:
        self._selected_id = None
        self.detail_title.configure(text="Select a snippet")
        self.detail_meta.configure(text="")
        self._set_text(self.detail_summary, "")
        self._set_text(self.detail_content, "")
        for child in self.tags_frame.winfo_children():
            child.destroy()
        self._set_detail_buttons("disabled")

    def _set_detail_buttons(self, state: str) -> None:
        for button in (self.edit_btn, self.analyze_btn, self.delete_btn):
            button.configure(state=state)

    # -- edit and analyse ---------------------------------------------------

    def _edit_selected(self) -> None:
        snippet = self._db.get_snippet(self._selected_id) if self._selected_id else None
        if snippet is not None:
            SnippetEditor(self, snippet, self._save_edit)

    def _save_edit(self, snippet_id: int, title: str, language: str, content: str) -> None:
        self._db.update_snippet(snippet_id, title, language, content)
        self.refresh()
        self.select_snippet(snippet_id)
        self.status_lbl.show(
            f"Saved “{title}”. Use Re-analyse to refresh its summary and tags.", STATUS_OK
        )

    def _analyze_selected(self) -> None:
        snippet = self._db.get_snippet(self._selected_id) if self._selected_id else None
        if snippet is not None:
            self._analyze(snippet["id"], snippet["title"], snippet["content"])

    def _analyze(self, snippet_id: int, title: str, content: str) -> None:
        def done(error: Optional[str]) -> None:
            if self._selected_id == snippet_id:
                self.select_snippet(snippet_id)
            if error:
                self.status_lbl.show(f"Could not analyse “{title}”: {error}", STATUS_WARN)
            else:
                self.status_lbl.show(f"“{title}” analysed.", STATUS_OK)

        self.status_lbl.show(f"Asking the local model about “{title}”…", ACCENT_START)
        analyze_snippet(self._db, self._worker, self._dispatcher, snippet_id, content, done)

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

        self.import_btn.configure(state="disabled")
        self.status_lbl.show(f"Reading {file_path.name}…", ACCENT_START)

        def read() -> None:  # a large PDF takes a while: keep the window alive
            try:
                text, error = self._extract_text(file_path), ""
            except Exception as exc:  # noqa: BLE001 — surface every failure to the user
                logger.warning("Import failed for %s: %s", file_path, exc)
                text, error = "", str(exc) or type(exc).__name__
            self._dispatcher.post(self._finish_import, file_path, text, error)

        threading.Thread(target=read, daemon=True, name="Import").start()

    def _finish_import(self, file_path: Path, text: str, error: str) -> None:
        self.import_btn.configure(state="normal")
        if error:
            self.status_lbl.show(f"Could not import {file_path.name}: {error}", STATUS_ERR)
            return
        if not text.strip():
            self.status_lbl.show(f"{file_path.name} contains no readable text.", STATUS_ERR)
            return

        snippet_id = self._db.save_snippet(
            title=file_path.stem,
            language=language_for(file_path.suffix),
            content=text,
            summary=f"Imported from {file_path.name}",
        )
        self.refresh()
        self.select_snippet(snippet_id)
        self._analyze(snippet_id, file_path.stem, text)
        self.status_lbl.show(
            f"Imported {file_path.name} — {len(text):,} characters saved. Analysing…",
            STATUS_OK,
        )

    @staticmethod
    def _extract_text(file_path: Path) -> str:
        suffix = file_path.suffix.lower()

        if suffix in TEXT_EXTENSIONS:
            return file_path.read_text(encoding="utf-8-sig", errors="replace")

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
            lines: list[str] = []
            for item in document.iter_inner_content():  # paragraphs and tables, in order
                if hasattr(item, "rows"):
                    lines += [" | ".join(c.text.strip() for c in row.cells) for row in item.rows]
                else:
                    lines.append(item.text)
            return "\n".join(line for line in lines if line.strip())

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


class SnippetEditor(ctk.CTkToplevel):
    """Small modal editor for the title, language and content of a snippet."""

    def __init__(self, parent, snippet: dict, on_save):
        super().__init__(parent, fg_color=BG_BASE)
        self._snippet_id = snippet["id"]
        self._on_save = on_save
        self.title("Edit snippet")
        self.geometry("820x600")
        self.minsize(560, 400)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(20, 10))
        languages = list(LANGUAGES)
        if snippet["language"] not in languages:
            languages.append(snippet["language"])
        self.lang_var = tk.StringVar(value=snippet["language"])
        ctk.CTkOptionMenu(
            top, values=languages, variable=self.lang_var, width=150, height=40,
            fg_color=BG_ELEVATED, button_color=BG_ELEVATED, button_hover_color=BG_HOVER,
            dropdown_fg_color=BG_ELEVATED, text_color=TEXT_PRIMARY,
        ).pack(side="right", padx=(10, 0))
        self.title_entry = ctk.CTkEntry(
            top, height=40, fg_color=BG_ELEVATED, border_width=1,
            border_color=BORDER_SUBTLE, font=(FONT_SEMIBOLD, 14),
        )
        self.title_entry.insert(0, snippet["title"])
        self.title_entry.pack(side="left", fill="x", expand=True)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=20, pady=(10, 20))
        ctk.CTkButton(
            buttons, text="Save", height=40, width=120, fg_color=ACCENT_START,
            hover_color="#05c090", text_color="#04140f", font=(FONT_SEMIBOLD, 13),
            command=self.save,
        ).pack(side="right")
        ctk.CTkButton(
            buttons, text="Cancel", height=40, width=100, fg_color="transparent",
            hover_color=BG_HOVER, border_width=1, border_color=BORDER_SUBTLE,
            text_color=TEXT_SECONDARY, command=self.destroy,
        ).pack(side="right", padx=(0, 10))
        self.status_lbl = StatusLabel(buttons)
        self.status_lbl.pack(side="left", fill="x", expand=True)

        self.content_text = ctk.CTkTextbox(
            self, wrap="none", undo=True, font=(MONO_FAMILY, 12), fg_color=BG_ELEVATED,
            text_color=TEXT_PRIMARY, border_width=1, border_color=BORDER_SUBTLE,
        )
        self.content_text.insert("1.0", snippet["content"])
        self.content_text.edit_reset()
        self.content_text.pack(fill="both", expand=True, padx=20)

        self.bind("<Control-s>", lambda _event: self.save())
        self.transient(parent.winfo_toplevel())
        self.after(100, self._take_focus)

    def _take_focus(self) -> None:
        try:
            self.grab_set()
            self.content_text.focus_set()
        except tk.TclError:  # closed, or not visible yet
            logger.debug("Editor could not take the focus", exc_info=True)

    def save(self) -> None:
        title = self.title_entry.get().strip()
        content = self.content_text.get("1.0", "end-1c")
        if not title or not content.strip():
            self.status_lbl.show("A title and content are required.", STATUS_ERR)
            return
        self.destroy()
        self._on_save(self._snippet_id, title, self.lang_var.get(), content)
