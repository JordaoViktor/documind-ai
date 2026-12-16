"""LLM provider protocol and local Ollama / deterministic fake adapters."""

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from documind.rag.errors import IngestionError
from documind.settings import Settings

SOURCE_TEXT_PATTERN = re.compile(
    r'<source id="(S\d+)"[^>]*>\s*(.*?)\s*</source>',
    re.DOTALL,
)


class LLMError(Exception):
    def __init__(self, code: str, *, retryable: bool = True) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class GenerationRequest:
    system_prompt: str
    user_prompt: str
    max_tokens: int
    temperature: float = 0.0


class LLMProvider(Protocol):
    @property
    def model_name(self) -> str: ...

    def generate(self, request: GenerationRequest) -> str: ...


class OllamaLLMProvider:
    """Calls a server-configured local Ollama instance; URLs are never user supplied."""

    def __init__(self, settings: Settings) -> None:
        self._base_url = settings.ollama_base_url.rstrip("/")
        self._model = settings.ollama_model
        self._timeout = settings.llm_timeout_seconds
        self._disable_thinking = settings.llm_disable_thinking

    @property
    def model_name(self) -> str:
        return self._model

    def generate(self, request: GenerationRequest) -> str:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "stream": False,
            "format": "json",
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
            },
        }
        if self._disable_thinking:
            payload["think"] = False
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(f"{self._base_url}/api/chat", json=payload)
        except httpx.HTTPError as exc:
            raise LLMError("llm_unavailable", retryable=True) from exc
        if response.status_code >= 400:
            raise LLMError("llm_request_failed", retryable=True)
        try:
            body = response.json()
            content = body["message"]["content"]
        except (KeyError, TypeError, ValueError) as exc:
            raise LLMError("llm_invalid_response", retryable=True) from exc
        if not isinstance(content, str):
            raise LLMError("llm_invalid_response", retryable=True)
        return content


class FakeLLMProvider:
    """Deterministic provider for CI: cites the first evidence block."""

    @property
    def model_name(self) -> str:
        return "fake-llm"

    def generate(self, request: GenerationRequest) -> str:
        match = SOURCE_TEXT_PATTERN.search(request.user_prompt)
        if match is None:
            return json.dumps(
                {
                    "answer": "There is insufficient evidence in the selected documents.",
                    "citations": [],
                    "sufficient_evidence": False,
                }
            )
        label = match.group(1)
        excerpt = " ".join(match.group(2).split())
        answer = f"{excerpt[:400]} [{label}]"
        return json.dumps(
            {
                "answer": answer,
                "citations": [label],
                "sufficient_evidence": True,
            }
        )


def create_llm_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "fake":
        return FakeLLMProvider()
    if settings.llm_provider == "ollama":
        return OllamaLLMProvider(settings)
    raise IngestionError("unsupported_llm_provider", retryable=False)
