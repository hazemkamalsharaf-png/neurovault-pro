"""Thin client for an OpenAI-compatible local LLM (LM Studio, llama.cpp…)."""

from __future__ import annotations

import logging
from typing import Any

import requests

from .settings import DEFAULT_ENDPOINT

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT = 180


class LlmError(RuntimeError):
    """Raised when the local model cannot answer."""


class LlmClient:
    """Stateless HTTP client for the chat-completions endpoint."""

    def __init__(self, endpoint: str = DEFAULT_ENDPOINT):
        self.endpoint = (endpoint or DEFAULT_ENDPOINT).rstrip("/")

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
            "model": "local-model",  # LM Studio ignores the value
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        try:
            response = requests.post(
                f"{self.endpoint}/chat/completions",
                json=payload,
                timeout=timeout,
            )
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

        try:
            data = response.json()
            return str(data["choices"][0]["message"]["content"]).strip()
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LlmError("Unexpected response format from the model.") from exc

    def ping(self, timeout: float = 3.0) -> bool:
        """Return ``True`` when the endpoint answers its model listing."""
        try:
            response = requests.get(f"{self.endpoint}/models", timeout=timeout)
            return response.ok
        except requests.exceptions.RequestException:
            return False
