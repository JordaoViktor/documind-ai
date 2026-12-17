"""Provisional token streaming helpers."""

from documind.infrastructure.llm import (
    FakeLLMProvider,
    GenerationRequest,
    OllamaLLMProvider,
    extract_partial_answer,
)
from documind.settings import Settings


def test_extract_partial_answer_handles_escape_and_partial_json() -> None:
    assert extract_partial_answer('{"answer": "25 days\\n[25') == "25 days\n[25"
    assert extract_partial_answer('{"citations": ["S1"]') == ""


def test_fake_provider_stream_emits_chunks_that_rebuild_answer() -> None:
    provider = FakeLLMProvider()
    request = GenerationRequest(
        system_prompt="s",
        user_prompt='<evidence><source id="S1">hello world</source></evidence>',
        max_tokens=64,
    )
    chunks: list[str] = []
    raw = provider.generate_stream(request, chunks.append)
    answer = extract_partial_answer(raw)
    assert "hello world [S1]" in answer
    assert "".join(chunks) == answer


def test_ollama_provider_metadata_name() -> None:
    provider = OllamaLLMProvider(Settings(ollama_model="qwen3:4b"))
    assert provider.model_name == "qwen3:4b"
