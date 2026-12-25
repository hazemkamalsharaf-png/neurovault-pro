"""AI worker tests with a stubbed model client (no network)."""

from __future__ import annotations

import json
import unittest
from typing import Optional

from neurovault import llm
from neurovault.worker import (
    CHAT_SYSTEM_PROMPT,
    SUMMARIZE_PROMPT,
    TAG_PROMPT,
    AiTask,
    AiWorker,
    TaskType,
    parse_tags,
)


class StubClient:
    """Records the messages it receives and returns a canned reply."""

    def __init__(self, reply: str = "ok", error: Optional[Exception] = None):
        self.endpoint = "http://stub"
        self.reply = reply
        self.error = error
        self.calls: list[dict] = []

    def chat(self, messages, **kwargs) -> str:
        self.calls.append({"messages": messages, **kwargs})
        if self.error:
            raise self.error
        return self.reply

    def ping(self, timeout: float = 3.0) -> bool:
        return self.error is None


def make_task(task_type: TaskType, prompt: str) -> AiTask:
    return AiTask(task_type=task_type, prompt=prompt, callback=lambda *_: None)


class ParseTagsTests(unittest.TestCase):
    def test_normalises_and_deduplicates(self) -> None:
        self.assertEqual(
            parse_tags("Python, Async IO, #sqlite, , python"),
            ["python", "async-io", "sqlite"],
        )

    def test_limits_to_five(self) -> None:
        self.assertEqual(len(parse_tags("a, b, c, d, e, f, g")), 5)


class AiWorkerTests(unittest.TestCase):
    def _worker_with(self, client: StubClient) -> AiWorker:
        worker = AiWorker()
        worker._client_for_current_endpoint = lambda: client  # type: ignore[method-assign]
        return worker

    def test_summarize_uses_the_snippet(self) -> None:
        client = StubClient(reply="A summary.")
        worker = self._worker_with(client)

        result, error = worker._process(
            make_task(TaskType.SUMMARIZE, SUMMARIZE_PROMPT.format(content="print('hi')"))
        )

        self.assertIsNone(error)
        self.assertEqual(result, "A summary.")
        self.assertIn("print('hi')", client.calls[0]["messages"][0]["content"])

    def test_auto_tag_returns_json_list(self) -> None:
        client = StubClient(reply="Python, SQLite, GUI")
        worker = self._worker_with(client)

        result, error = worker._process(
            make_task(TaskType.AUTO_TAG, TAG_PROMPT.format(content="code"))
        )

        self.assertIsNone(error)
        self.assertEqual(json.loads(result), ["python", "sqlite", "gui"])

    def test_chat_prepends_system_prompt(self) -> None:
        client = StubClient(reply="Answer")
        worker = self._worker_with(client)
        messages = [{"role": "user", "content": "what is in my vault?"}]

        result, error = worker._process(make_task(TaskType.CHAT, json.dumps(messages)))

        self.assertIsNone(error)
        self.assertEqual(result, "Answer")
        sent = client.calls[0]["messages"]
        self.assertEqual(sent[0]["role"], "system")
        self.assertEqual(sent[-1]["content"], "what is in my vault?")

    def test_chat_keeps_instructions_when_context_is_present(self) -> None:
        client = StubClient(reply="Answer")
        worker = self._worker_with(client)
        messages = [
            {"role": "system", "content": "Relevant snippets: CONTEXT"},
            {"role": "user", "content": "q"},
        ]

        worker._process(make_task(TaskType.CHAT, json.dumps(messages)))

        sent = client.calls[0]["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user"])
        self.assertIn(CHAT_SYSTEM_PROMPT, sent[0]["content"])
        self.assertIn("CONTEXT", sent[0]["content"])

    def test_llm_error_is_returned_as_message(self) -> None:
        client = StubClient(error=llm.LlmError("LM Studio is not reachable."))
        worker = self._worker_with(client)

        result, error = worker._process(
            make_task(TaskType.SUMMARIZE, SUMMARIZE_PROMPT.format(content="x"))
        )

        self.assertEqual(result, "")
        self.assertIsNotNone(error)
        self.assertIn("not reachable", str(error))

    def test_empty_prompt_is_rejected(self) -> None:
        worker = self._worker_with(StubClient())

        result, error = worker._process(make_task(TaskType.SUMMARIZE, "   "))

        self.assertEqual(result, "")
        self.assertIsNotNone(error)


if __name__ == "__main__":
    unittest.main()
