"""Background AI worker: one queue, one thread, callbacks off the UI thread.

The UI must never call HTTP directly.  Every request goes through this worker;
results are delivered on the worker thread and the UI is responsible for
marshalling them back (see :class:`neurovault.widgets.UiDispatcher`).
"""

from __future__ import annotations

import json
import logging
import queue
import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional

from . import llm
from .settings import SettingsManager

logger = logging.getLogger(__name__)

SUMMARIZE_PROMPT = (
    "You are a precise technical writer. Summarise the following snippet in "
    "one short paragraph of at most 80 words. Reply with the summary only — "
    "no preamble, no markdown, no quotes.\n\n{content}"
)

TAG_PROMPT = (
    "You are a code librarian. Suggest up to five lowercase, hyphen-separated "
    "tags for the following snippet (for example: python-async, sqlite, gui). "
    "Reply with the tags separated by commas and nothing else.\n\n{content}"
)

CHAT_SYSTEM_PROMPT = (
    "You are NeuroVault Pro's assistant. Answer questions about the user's "
    "saved code snippets and notes using the context provided. Be concise and "
    "concrete. If the context does not contain the answer, say so instead of "
    "inventing one."
)

MAX_PROMPT_CHARS = 6000


class TaskType(str, Enum):
    SUMMARIZE = "summarize"
    AUTO_TAG = "auto_tag"
    CHAT = "chat"


@dataclass
class AiTask:
    """A unit of work for the worker thread."""

    task_type: TaskType
    prompt: str
    callback: Callable[[str, Optional[str]], None]
    extra: dict = field(default_factory=dict)


def parse_tags(reply: str, limit: int = 5) -> list[str]:
    """Normalise a model reply such as ``"Python, async, sqlite"``."""
    tags: list[str] = []
    for raw in reply.replace("\n", ",").split(","):
        tag = raw.strip().strip("#`'\"").lower()
        tag = "-".join(tag.split())
        tag = "".join(ch for ch in tag if ch.isalnum() or ch in "-_")
        if tag and tag not in tags:
            tags.append(tag)
    return tags[:limit]


def with_system_prompt(messages: list[dict]) -> list[dict]:
    """Put the instructions and any vault context in ONE leading system message.

    Many chat templates reject a second system message, and dropping the
    instructions whenever context is present invites invented answers.
    """
    context = [m["content"] for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") != "system"]
    content = "\n\n".join([CHAT_SYSTEM_PROMPT, *context])
    return [{"role": "system", "content": content}, *rest]


class AiWorker:
    """Single-consumer background worker around :class:`llm.LlmClient`."""

    def __init__(self, settings_manager: SettingsManager | None = None):
        self._queue: queue.Queue[AiTask | None] = queue.Queue()
        self._settings = settings_manager
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="AiWorker"
        )
        self._running = False
        self._client_lock = threading.Lock()
        self._client_key = (self.endpoint.rstrip("/"), self._configured_model())
        self._client = llm.LlmClient(*self._client_key)

    # -- settings -----------------------------------------------------------

    @property
    def endpoint(self) -> str:
        if self._settings is not None:
            return self._settings.get_endpoint()
        return llm.DEFAULT_ENDPOINT

    def _configured_model(self) -> str:
        return self._settings.get_model() if self._settings is not None else ""

    def _client_for_current_endpoint(self) -> llm.LlmClient:
        with self._client_lock:
            wanted = (self.endpoint.rstrip("/"), self._configured_model())
            if wanted != self._client_key:
                self._client = llm.LlmClient(*wanted)
                self._client_key = wanted
            return self._client

    def _generation_options(self) -> dict[str, float | int]:
        if self._settings is None:
            return {"temperature": 0.3, "max_tokens": 1024, "timeout": llm.REQUEST_TIMEOUT}
        return {
            "temperature": self._settings.get_temperature(),
            "max_tokens": self._settings.get_max_tokens(),
            "timeout": self._settings.get_request_timeout(),
        }

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> None:
        if not self._running:
            self._running = True
            self._thread.start()
            logger.info("AI worker started.")

    def stop(self) -> None:
        """Ask the worker to exit once its current task finishes."""
        self._running = False
        self._queue.put(None)

    # -- public API ---------------------------------------------------------

    def summarize(self, content: str, callback: Callable[[str, Optional[str]], None]) -> None:
        self._enqueue(TaskType.SUMMARIZE, SUMMARIZE_PROMPT, content, callback)

    def auto_tag(self, content: str, callback: Callable[[str, Optional[str]], None]) -> None:
        self._enqueue(TaskType.AUTO_TAG, TAG_PROMPT, content, callback)

    def chat(self, messages: list[dict], callback: Callable[[str, Optional[str]], None]) -> None:
        self._queue.put(
            AiTask(
                task_type=TaskType.CHAT,
                prompt=json.dumps(messages),
                callback=callback,
            )
        )

    def is_available(self) -> bool:
        """Blocking health check — call it from a background thread."""
        return self._client_for_current_endpoint().ping()

    # -- internals ----------------------------------------------------------

    def _enqueue(
        self,
        task_type: TaskType,
        template: str,
        content: str,
        callback: Callable[[str, Optional[str]], None],
    ) -> None:
        prompt = template.format(content=content[:MAX_PROMPT_CHARS])
        self._queue.put(AiTask(task_type=task_type, prompt=prompt, callback=callback))

    def _run(self) -> None:
        while self._running:
            try:
                task = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if task is None:  # shutdown sentinel
                break
            try:
                result, error = self._process(task)
            except Exception:  # noqa: BLE001 — never kill the worker thread
                logger.exception("Unhandled worker failure")
                result, error = "", "Unexpected worker failure — see log."
            try:
                task.callback(result, error)
            except Exception:  # noqa: BLE001
                logger.exception("Task callback failed")

    def _process(self, task: AiTask) -> tuple[str, Optional[str]]:
        if not task.prompt.strip():
            return "", "Empty prompt."
        client = self._client_for_current_endpoint()
        options = self._generation_options()
        try:
            if task.task_type is TaskType.CHAT:
                messages = with_system_prompt(json.loads(task.prompt))
                return client.chat(messages, **options), None

            reply = client.chat(
                [{"role": "user", "content": task.prompt}], **options
            )
            if task.task_type is TaskType.AUTO_TAG:
                return json.dumps(parse_tags(reply)), None
            return reply, None
        except llm.LlmError as exc:
            return "", str(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("AI request failed")
            return "", str(exc)
