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
    # Arabic, including common Egyptian forms
    "في", "من", "على", "الى", "إلى", "عن", "مع", "هذا", "هذه", "ذلك", "التي", "الذي",
    "كيف", "ماذا", "لماذا", "متى", "اين", "أين", "هل", "كان", "كانت", "عند", "بعد",
    "قبل", "كل", "بعض", "غير", "لكن", "ازاي", "إزاي", "ايه", "إيه", "ليه", "فين",
    "كده", "كدا", "عشان", "علشان", "بتاع", "بتاعة", "بتاعي", "عايز", "عاوز", "اللي",
    "ده", "دي", "دول", "مش", "انا", "أنا", "انت", "أنت", "اعمل", "أعمل", "ممكن",
    "الكود", "كود",
}

# Longest first. The article is dropped so "الترجمة" also finds "ترجمة".
_ARTICLES = ("وال", "بال", "فال", "كال", "ال", "لل")


def extract_keywords(text: str, limit: int = 12) -> list[str]:
    """Pull meaningful search terms out of a natural-language question."""
    words = re.findall(r"[\w\u064b-\u0652-]+", text.lower())
    keywords: list[str] = []
    for word in words:
        if len(word) < 3 or word in STOPWORDS:
            continue
        for article in _ARTICLES:
            if word.startswith(article) and len(word) - len(article) >= 3:
                word = word[len(article):]
                break
        if word not in keywords and word not in STOPWORDS:
            keywords.append(word)
    return keywords[:limit]


def best_excerpt(body: str, keywords: list[str], size: int) -> str:
    """The *size* characters of *body* that mention the most keywords."""
    body = body.strip()
    if len(body) <= size:
        return body
    lower = body.lower()
    best_start, best_score = 0, (0, 0)
    step = max(1, size // 2)
    for start in range(0, len(body), step):
        window = lower[start:start + size]
        counts = [window.count(word) for word in keywords]
        score = (sum(1 for count in counts if count), sum(counts))
        if score > best_score:
            best_start, best_score = start, score
    excerpt = body[best_start:best_start + size].strip()
    lead = "… " if best_start else ""
    return lead + excerpt + (" …" if best_start + size < len(body) else "")


def model_turns(messages: list[dict], limit: int) -> list[dict]:
    """The latest messages as strict user/assistant turns, ending with a user.

    Chat templates reject two questions in a row, which is what an unanswered
    question from an earlier session looks like.
    """
    turns: list[dict] = []
    for message in messages:
        if turns and turns[-1]["role"] == message["role"]:
            turns.pop()
        turns.append(message)
    turns = turns[-limit:]
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    return turns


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
        self._status_job: str | None = None
        self._conversation = 0  # changes on Clear, so a late reply is dropped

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
        """Ping the model off the UI thread and update the badge.

        Exactly one poll is ever scheduled, however often the page is opened.
        """
        if self._status_job is not None:
            self.after_cancel(self._status_job)
        self._status_job = self.after(STATUS_POLL_MS, self.check_status)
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
        message_id = self._db.append_chat_message("user", text)
        self._append("user", text)

        self._trim_history()
        context = self._build_context(text)
        messages = model_turns(self._messages, self._history_limit())
        if context:
            messages.insert(
                0,
                {
                    "role": "system",
                    "content": "Relevant snippets from the user's vault:\n\n" + context,
                },
            )

        self._set_sending(True)
        self._show_thinking()
        conversation = self._conversation
        self._worker.chat(
            messages,
            lambda result, error: self._dispatcher.post(
                self._finish_reply, conversation, message_id, result, error
            ),
        )

    def _finish_reply(
        self, conversation: int, message_id: int, result: str, error: Optional[str]
    ) -> None:
        self._set_sending(False)
        if conversation != self._conversation:
            return  # the chat was cleared while the model was answering
        self._hide_thinking()
        if error:
            # Forget the unanswered question, but hand it back for another try.
            question = self._messages.pop()["content"]
            self._db.delete_chat_message(message_id)
            if not self.entry.get().strip():
                self.entry.delete(0, "end")
                self.entry.insert(0, question)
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
        results = self._db.rank_snippets(keywords, MAX_CONTEXT_SNIPPETS)
        if not results:
            return ""

        parts: list[str] = []
        for snippet in results:
            summary = (snippet.get("summary") or "").strip() or "no summary"
            body = best_excerpt(
                snippet.get("content") or "", keywords, CONTENT_PREVIEW_CHARS
            )
            parts.append(
                f"### {snippet['title']} ({snippet['language']})\n"
                f"Summary: {summary}\n"
                f"Content:\n{body}"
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

    def _show_thinking(self) -> None:
        self.display.configure(state="normal")
        self.display.insert("end", "   Thinking…\n", "thinking")
        self.display.see("end")
        self.display.configure(state="disabled")

    def _hide_thinking(self) -> None:
        spans = self.display.tag_ranges("thinking")
        if spans:
            self.display.configure(state="normal")
            self.display.delete(spans[0], spans[-1])
            self.display.configure(state="disabled")

    def _append_system_note(self, note: str) -> None:
        self.display.configure(state="normal")
        self.display.insert("end", f"   {note}\n")
        self.display.see("end")
        self.display.configure(state="disabled")

    def _clear_chat(self) -> None:
        self._conversation += 1
        self._messages.clear()
        self._db.clear_chat_history()
        self.display.configure(state="normal")
        self.display.delete("1.0", "end")
        self.display.configure(state="disabled")
        self._append_system_note("Chat cleared. History was deleted from the database.")
