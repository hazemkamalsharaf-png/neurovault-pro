"""HTTP client and chat helper tests (no network)."""

from __future__ import annotations

import unittest
from unittest import mock

import requests

from neurovault import llm
from neurovault.ui.chat import best_excerpt, extract_keywords, model_turns


def response(payload, status: int = 200) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result.json = lambda: payload  # type: ignore[method-assign]
    result._content = str(payload).encode()
    return result


def answer(content, **choice):
    return response({"choices": [{"message": {"content": content}, **choice}]})


class LlmClientTests(unittest.TestCase):
    def _chat(self, *replies, **options) -> tuple[str, mock.Mock]:
        with mock.patch.object(llm.requests, "post", side_effect=replies) as post:
            return llm.LlmClient(**options).chat([]), post

    def test_reasoning_is_removed(self) -> None:
        for raw in ("<think>x</think>Answer", "x</think>\nAnswer", "Answer"):
            self.assertEqual(self._chat(answer(raw))[0], "Answer")

    def test_missing_answer_is_an_error(self) -> None:
        with self.assertRaisesRegex(llm.LlmError, "Max tokens"):
            self._chat(answer(None, finish_reason="length"))
        with self.assertRaisesRegex(llm.LlmError, "empty answer"):
            self._chat(answer("<think>never finished"))

    def test_server_that_needs_a_model_name(self) -> None:
        models = response({"data": [{"id": "nomic-embed"}, {"id": "qwen"}]})
        with mock.patch.object(llm.requests, "get", return_value=models):
            text, post = self._chat(
                response({"error": "model 'local-model' not found"}, 404), answer("ok")
            )
        self.assertEqual(text, "ok")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "qwen")

    def test_other_errors_do_not_switch_models(self) -> None:
        with self.assertRaisesRegex(llm.LlmError, "400"):
            self._chat(response({"error": "context too long"}, 400))

    def test_configured_model_is_sent(self) -> None:
        _text, post = self._chat(answer("ok"), model="mine")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "mine")


class ChatHelperTests(unittest.TestCase):
    def test_arabic_keywords(self) -> None:
        self.assertEqual(
            extract_keywords("ازاي اعمل الترجمة في sqlite؟"), ["ترجمة", "sqlite"]
        )

    def test_excerpt_centres_on_the_match(self) -> None:
        body = "intro " * 500 + "the wal mode detail " + "outro " * 500
        self.assertIn("wal mode", best_excerpt(body, ["wal"], 300))
        self.assertEqual(best_excerpt("a\nb", ["x"], 300), "a\nb")

    def test_turns_alternate_and_start_with_the_user(self) -> None:
        roles = ["user", "user", "assistant", "user", "assistant", "user"]
        turns = model_turns([{"role": r, "content": str(i)} for i, r in enumerate(roles)], 4)
        self.assertEqual([t["content"] for t in turns], ["3", "4", "5"])


if __name__ == "__main__":
    unittest.main()
