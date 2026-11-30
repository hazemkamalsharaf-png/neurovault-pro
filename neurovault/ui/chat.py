"""AI Chat: conversational RAG over the saved snippets."""

from __future__ import annotations

import logging
import re
import threading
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
    STATUS_ERR,
    STATUS_OK,
    STATUS_WARN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from ..widgets import GlowBadge, SectionCard, UiDispatcher

logger = logging.getLogger(__name__)

MAX_CONTEXT_SNIPPETS = 5
CONTENT_PREVIEW_CHARS = 700
STATUS_POLL_MS = 15_000

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "what", "how", "why",
    "does", "did", "are", "was", "were", "can", "you", "your", "about",
    "from", "into", "use", "using", "code", "snippet", "snippets", "have",
    "has", "any", "all", "not", "but", "they", "them", "our", "out",
}


def extract_keywords(text: str, limit: int = 12) -> list[str]:
    """Pull meaningful search terms out of a natural-language question."""
    words = re.findall(r"[\w\u0600-\u06ff-]+", text.lower())
    keywords: list[str] = []
    for word in words:
        if len(word) < 3 or word in STOPWORDS or word in keywords:
            continue
        keywords.append(word)
    return keywords[:limit]


class ChatFrame(ctk.CTkFrame):
    """Chat surface backed by the local model and the snippet database."""

    def __init__(self, parent, db, worker, settings_mgr, dispatcher: UiDispatcher):
        super().__init__(parent, fg_color=BG_BASE)
        self._db = db
        self._worker = worker
        self._settings = settings_mgr
        self._dispatcher = dispatcher
        self._messages: list[dict] = []
        self._sending = False
        self._checking_status = False

        # -- Header ---------------------------------------------------------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=40, pady=(32, 0))

        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left", anchor="n")
        ctk.CTkLabel(
            titles, text="AI Chat", font=(FONT_SEMIBOLD, 30), text_color=TEXT_PRIMARY
        ).pack(anchor="w")
        ctk.CTkLabel(
            titles,
            text="Ask questions — answers are grounded in your own snippets.",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_SECONDARY,
        ).pack(anchor="w", pady=(2, 0))

        self.badge = GlowBadge(header, "Checking…", STATUS_WARN)
        self.badge.pack(side="right", pady=(8, 0))

        ctk.CTkButton(
            header,
            text="Clear Chat",
            font=(FONT_SEMIBOLD, 12),
            fg_color="transparent",
            hover_color=BG_HOVER,
            corner_radius=10,
            height=38,
            width=110,
            border_width=1,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_SECONDARY,
            command=self._clear_chat,
        ).pack(side="right", padx=(0, 10))

        # -- Conversation ---------------------------------------------------
        card = SectionCard(self)
        card.pack(fill="both", expand=True, padx=40, pady=(16, 8))

        self.display = ctk.CTkTextbox(
            card,
            wrap="word",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_PRIMARY,
            fg_color=BG_ELEVATED,
            corner_radius=12,
        )
        self.display.pack(fill="both", expand=True, padx=8, pady=8)
        self.display.configure(state="disabled")

        # -- Composer -------------------------------------------------------
        composer = ctk.CTkFrame(self, fg_color="transparent")
        composer.pack(fill="x", padx=40, pady=(0, 28))

        self.entry = ctk.CTkEntry(
            composer,
            placeholder_text="Ask about your saved snippets …",
            height=48,
            corner_radius=14,
            fg_color=BG_ELEVATED,
            border_width=1,
            border_color=BORDER_SUBTLE,
        )
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", self._handle_return)

        self.send_btn = ctk.CTkButton(
            composer,
            text="Send",
            font=(FONT_SEMIBOLD, 14),
            fg_color=ACCENT_START,
            hover_color="#05c090",
            corner_radius=14,
            height=48,
            width=100,
            text_color="#04140f",
            command=self.send,
        )
        self.send_btn.pack(side="right", padx=(12, 0))

        self._restore_history()
        self.check_status()

    # -- status -------------------------------------------------------------

    def check_status(self) -> None:
        """Ping the model off the UI thread and update the badge."""
        if self._checking_status:
            return
        self._checking_status = True

        def probe() -> None:
            try:
                online = self._worker.is_available()
            except Exception:  # noqa: BLE001
                online = False
            self._dispatcher.post(self._apply_status, online)

        threading.Thread(target=probe, daemon=True, name="LlmStatus").start()
        self.after(STATUS_POLL_MS, self.check_status)

    def _apply_status(self, online: bool) -> None:
        self._checking_status = False
        if online:
            self.badge.set_status("LLM Online", STATUS_OK)
        else:
            self.badge.set_status("LLM Offline", STATUS_ERR)

    # -- conversation -------------------------------------------------------

    def _restore_history(self) -> None:
        limit = self._history_limit()
        history = self._db.get_chat_history(limit)
        for message in history:
            self._messages.append(
                {"role": message["role"], "content": message["content"]}
            )
            self._append(message["role"], message["content"])
        if history:
            self._append_system_note(
                f"Restored the last {len(history)} messages from local history."
            )

    def _handle_return(self, _event: tk.Event) -> str:
        self.send()
        return "break"

    def send(self) -> None:
        if self._sending:
            return
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")

        self._messages.append({"role": "user", "content": text})
        self._db.append_chat_message("user", text)
        self._append("user", text)

        self._trim_history()
        context = self._build_context(text)
        messages = list(self._messages)
        if context:
            messages.insert(
                0,
                {
                    "role": "system",
                    "content": "Relevant snippets from the user's vault:\n\n" + context,
                },
            )

        self._set_sending(True)
        self._append_system_note("Thinking…")
        self._worker.chat(messages, self._on_reply)

    def _on_reply(self, result: str, error: Optional[str]) -> None:
        self._dispatcher.post(self._finish_reply, result, error)

    def _finish_reply(self, result: str, error: Optional[str]) -> None:
        self._set_sending(False)
        if error:
            self._append("assistant", f"⚠ {error}")
            return
        self._messages.append({"role": "assistant", "content": result})
        self._db.append_chat_message("assistant", result)
        self._append("assistant", result)

    def _set_sending(self, sending: bool) -> None:
        self._sending = sending
        self.send_btn.configure(
            state="disabled" if sending else "normal",
            text="…" if sending else "Send",
        )

    # -- context ------------------------------------------------------------

    def _build_context(self, question: str) -> str:
        keywords = extract_keywords(question)
        results: list[dict] = []
        if keywords:
            results = self._db.search_snippets(" ".join(keywords), match="any")
        if not results:
            return ""

        parts: list[str] = []
        for snippet in results[:MAX_CONTEXT_SNIPPETS]:
            summary = (snippet.get("summary") or "").strip() or "no summary"
            body = (snippet.get("content") or "").strip().replace("\n", " ")
            parts.append(
                f"### {snippet['title']} ({snippet['language']})\n"
                f"Summary: {summary}\n"
                f"Content: {body[:CONTENT_PREVIEW_CHARS]}"
            )
        return "\n\n---\n\n".join(parts)

    def _history_limit(self) -> int:
        return self._settings.get_chat_history_limit()

    def _trim_history(self) -> None:
        limit = self._history_limit()
        if len(self._messages) > limit:
            self._messages = self._messages[-limit:]

    # -- rendering ----------------------------------------------------------

    def _append(self, role: str, content: str) -> None:
        label = "You" if role == "user" else "NeuroVault"
        self.display.configure(state="normal")
        self.display.insert("end", f"\n{label}\n", ())
        self.display.insert("end", content.strip() + "\n")
        self.display.see("end")
        self.display.configure(state="disabled")

    def _append_system_note(self, note: str) -> None:
        self.display.configure(state="normal")
        self.display.insert("end", f"   {note}\n")
        self.display.see("end")
        self.display.configure(state="disabled")

    def _clear_chat(self) -> None:
        self._messages.clear()
        self._db.clear_chat_history()
        self.display.configure(state="normal")
        self.display.delete("1.0", "end")
        self.display.configure(state="disabled")
        self._append_system_note("Chat cleared. History was deleted from the database.")
