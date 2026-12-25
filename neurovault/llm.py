"""Thin client for an OpenAI-compatible local LLM (LM Studio, llama.cpp…)."""

from __future__ import annotations

import logging
import re
from typing import Any

import requests

from .settings import DEFAULT_ENDPOINT

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT = 180

# LM Studio and llama.cpp ignore the name and use the loaded model.
DEFAULT_MODEL = "local-model"

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.S | re.I)


def strip_thinking(text: str) -> str:
    """Remove the reasoning that some models leak into the answer."""
    text = _THINK_BLOCK.sub("", text or "")
    # Some chat templates emit only the closing tag.
    text = re.split(r"</think>", text, flags=re.I)[-1]
    # An unterminated block means the answer never started.
    return re.split(r"<think>", text, flags=re.I)[0].strip()


def _model_not_found(response: requests.Response) -> bool:
    if response.status_code not in (400, 404):
        return False
    text = response.text.lower()
    return "model" in text and any(
        phrase in text for phrase in ("not found", "not exist", "invalid model", "unknown model")
    )


class LlmError(RuntimeError):
    """Raised when the local model cannot answer."""


class LlmClient:
    """Stateless HTTP client for the chat-completions endpoint."""

    def __init__(self, endpoint: str = DEFAULT_ENDPOINT, model: str = ""):
        self.endpoint = (endpoint or DEFAULT_ENDPOINT).rstrip("/")
        self.model = (model or "").strip()

    # -- requests -----------------------------------------------------------

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 1024,
        timeout: int = REQUEST_TIMEOUT,
    ) -> str:
        """Send a chat request and return the assistant text."""
        payload: dict[str, Any] = {
            "model": self.model or DEFAULT_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        try:
            response = self._post(payload, timeout)
            if not self.model and _model_not_found(response):
                # Ollama and similar servers insist on a real model name.
                detected = self._first_model()
                if detected:
                    payload["model"] = detected
                    response = self._post(payload, timeout)
                    if response.ok:
                        self.model = detected
            response.raise_for_status()
        except requests.exceptions.ConnectionError as exc:
            raise LlmError(
                "LM Studio is not reachable. Start it and make sure a model "
                f"is loaded at {self.endpoint}."
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise LlmError(
                f"The model did not answer within {timeout}s. "
                "Increase the timeout in Settings or use a smaller model."
            ) from exc
        except requests.exceptions.HTTPError as exc:
            raise LlmError(f"The model returned HTTP {exc.response.status_code}.") from exc
        except requests.exceptions.RequestException as exc:
            raise LlmError(f"Could not reach the model: {exc}") from exc

        try:
            data = response.json()
            choice = data["choices"][0]
            text = strip_thinking(choice["message"].get("content") or "")
            finish_reason = choice.get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LlmError("Unexpected response format from the model.") from exc
        if not text:
            if finish_reason == "length":
                raise LlmError(
                    "The model used all its tokens before answering. "
                    "Increase Max tokens in Settings."
                )
            raise LlmError("The model returned an empty answer.")
        return text

    def _post(self, payload: dict[str, Any], timeout: int) -> requests.Response:
        return requests.post(
            f"{self.endpoint}/chat/completions", json=payload, timeout=timeout
        )

    def _first_model(self) -> str:
        """First chat model the server lists, or an empty string."""
        try:
            response = requests.get(f"{self.endpoint}/models", timeout=5)
            names = [str(item["id"]) for item in response.json()["data"]]
        except (requests.exceptions.RequestException, ValueError, KeyError, TypeError):
            return ""
        return next((name for name in names if "embed" not in name.lower()), "")

    def ping(self, timeout: float = 3.0) -> bool:
        """Return ``True`` when the endpoint answers its model listing."""
        try:
            response = requests.get(f"{self.endpoint}/models", timeout=timeout)
            return response.ok
        except requests.exceptions.RequestException:
            return False
