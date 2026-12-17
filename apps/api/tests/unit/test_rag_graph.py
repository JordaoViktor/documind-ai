"""LangGraph query workflow tests with deterministic fakes."""

import json
from uuid import uuid4

import pytest

from documind.rag.graph import build_query_graph
from documind.rag.prompts import RetrievedChunk
from documind.settings import Settings


def _chunk(text: str = "Employees receive 25 days of annual leave.") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid4(),
        workspace_id=uuid4(),
        document_id=uuid4(),
        version_id=uuid4(),
        version=1,
        document_title="Leave Policy",
        chunk_index=0,
        page_start=1,
        page_end=1,
        text=text,
        similarity=0.9,
    )


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"graph_max_retries": 1}
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


async def _run(graph: object, question: str = "How many leave days?") -> dict[str, object]:
    state: dict[str, object] = {
        "request_id": "req-1",
        "workspace_id": str(uuid4()),
        "user_id": str(uuid4()),
        "conversation_id": str(uuid4()),
        "question": question,
        "document_ids": None,
        "timings": {},
        "retry_count": 0,
    }
    result: dict[str, object] = await graph.ainvoke(state)  # type: ignore[attr-defined]
    return result


@pytest.mark.asyncio
async def test_grounded_answer_has_server_assembled_citation() -> None:
    chunk = _chunk()

    async def retrieve(
        workspace_id: str,
        question: str,
        document_ids: list[str] | None,
    ) -> list[RetrievedChunk]:
        del workspace_id, question, document_ids
        return [chunk]

    async def generate(system_prompt: str, user_prompt: str, on_delta: object) -> str:
        del system_prompt, user_prompt, on_delta
        return json.dumps(
            {
                "answer": "Employees receive 25 days [S1].",
                "citations": ["S1"],
                "sufficient_evidence": True,
            }
        )

    graph = build_query_graph(retrieve=retrieve, generate=generate, settings=_settings())
    result = await _run(graph)
    assert result["grounded"] is True
    assert result["abstained"] is False
    citations = result["citations"]
    assert isinstance(citations, list) and len(citations) == 1
    assert citations[0]["document_id"] == str(chunk.document_id)
    assert citations[0]["page_start"] == 1


@pytest.mark.asyncio
async def test_invalid_citation_triggers_one_repair_attempt_then_succeeds() -> None:
    chunk = _chunk()
    calls = 0

    async def retrieve(
        workspace_id: str,
        question: str,
        document_ids: list[str] | None,
    ) -> list[RetrievedChunk]:
        del workspace_id, question, document_ids
        return [chunk]

    async def generate(system_prompt: str, user_prompt: str, on_delta: object) -> str:
        nonlocal calls
        del system_prompt, user_prompt, on_delta
        calls += 1
        if calls == 1:
            return json.dumps(
                {
                    "answer": "25 days [S9]",
                    "citations": ["S9"],
                    "sufficient_evidence": True,
                }
            )
        return json.dumps(
            {
                "answer": "25 days [S1]",
                "citations": ["S1"],
                "sufficient_evidence": True,
            }
        )

    graph = build_query_graph(retrieve=retrieve, generate=generate, settings=_settings())
    result = await _run(graph)
    assert calls == 2
    assert result["grounded"] is True
    assert result["retry_count"] == 1


@pytest.mark.asyncio
async def test_invalid_answer_after_retry_abstains() -> None:
    chunk = _chunk()

    async def retrieve(
        workspace_id: str,
        question: str,
        document_ids: list[str] | None,
    ) -> list[RetrievedChunk]:
        del workspace_id, question, document_ids
        return [chunk]

    async def generate(system_prompt: str, user_prompt: str, on_delta: object) -> str:
        del system_prompt, user_prompt, on_delta
        return "not valid json"

    graph = build_query_graph(retrieve=retrieve, generate=generate, settings=_settings())
    result = await _run(graph)
    assert result["grounded"] is False
    assert result["abstained"] is True
    assert result["citations"] == []
    assert "insufficient evidence" in str(result["answer"]).lower()


@pytest.mark.asyncio
async def test_no_evidence_abstains_without_calling_llm() -> None:
    called = False

    async def retrieve(
        workspace_id: str,
        question: str,
        document_ids: list[str] | None,
    ) -> list[RetrievedChunk]:
        del workspace_id, question, document_ids
        return []

    async def generate(system_prompt: str, user_prompt: str, on_delta: object) -> str:
        nonlocal called
        del system_prompt, user_prompt, on_delta
        called = True
        return "{}"

    graph = build_query_graph(retrieve=retrieve, generate=generate, settings=_settings())
    result = await _run(graph, question="Qual é a capital da França?")
    assert called is False
    assert result["grounded"] is False
    assert "evidências" in str(result["answer"])


@pytest.mark.asyncio
async def test_emit_receives_stage_status_events() -> None:
    chunk = _chunk()
    events: list[dict[str, object]] = []

    async def retrieve(
        workspace_id: str,
        question: str,
        document_ids: list[str] | None,
    ) -> list[RetrievedChunk]:
        del workspace_id, question, document_ids
        return [chunk]

    async def generate(system_prompt: str, user_prompt: str, on_delta: object) -> str:
        del system_prompt, user_prompt
        if callable(on_delta):
            on_delta("25 days")
        return json.dumps(
            {
                "answer": "25 days [S1]",
                "citations": ["S1"],
                "sufficient_evidence": True,
            }
        )

    graph = build_query_graph(retrieve=retrieve, generate=generate, settings=_settings())
    state: dict[str, object] = {
        "request_id": "req-1",
        "workspace_id": str(uuid4()),
        "user_id": str(uuid4()),
        "conversation_id": str(uuid4()),
        "question": "How many leave days?",
        "document_ids": None,
        "timings": {},
        "retry_count": 0,
    }
    await graph.ainvoke(
        state,
        config={"configurable": {"emit": events.append}},
    )
    stages = [event.get("stage") for event in events if "stage" in event]
    assert stages == ["retrieving", "retrieved", "generating", "validating_answer"]
    assert {"delta": "25 days"} in events
