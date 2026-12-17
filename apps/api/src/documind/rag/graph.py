"""Typed LangGraph RAG query workflow with bounded retry and abstention."""

import time
from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from documind.rag.prompts import RetrievedChunk, build_prompt
from documind.rag.validation import (
    abstention_message,
    assemble_citations,
    validate_answer,
)
from documind.settings import Settings

RetrieveFn = Callable[[str, str, list[str] | None], Awaitable[list[RetrievedChunk]]]
GenerateFn = Callable[[str, str, Callable[[str], None]], Awaitable[str]]


class QueryState(TypedDict, total=False):
    request_id: str
    workspace_id: str
    user_id: str
    conversation_id: str
    question: str
    document_ids: list[str] | None
    evidence: list[RetrievedChunk]
    draft_raw: str
    validation_errors: list[str]
    retry_count: int
    should_retry: bool
    answer: str
    grounded: bool
    abstained: bool
    citations: list[dict[str, object]]
    cited_labels: list[str]
    timings: dict[str, int]


def _emit(config: RunnableConfig, event: dict[str, object]) -> None:
    configurable = config.get("configurable")
    if not isinstance(configurable, dict):
        return
    emit = configurable.get("emit")
    if callable(emit):
        emit(event)


def _labels(chunks: list[RetrievedChunk]) -> dict[str, RetrievedChunk]:
    return {f"S{index}": chunk for index, chunk in enumerate(chunks, start=1)}


def build_query_graph(
    *,
    retrieve: RetrieveFn,
    generate: GenerateFn,
    settings: Settings,
) -> Any:
    async def retrieve_node(
        state: QueryState,
        config: RunnableConfig,
    ) -> QueryState:
        _emit(config, {"stage": "retrieving"})
        started = time.perf_counter()
        chunks = await retrieve(
            state["workspace_id"],
            state["question"],
            state.get("document_ids"),
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        timings = dict(state.get("timings", {}))
        timings["retrieval_ms"] = elapsed
        _emit(config, {"stage": "retrieved", "chunks": len(chunks)})
        return {"evidence": chunks, "timings": timings}

    def route_evidence(state: QueryState) -> str:
        return "generate" if state.get("evidence") else "abstain"

    async def generate_node(
        state: QueryState,
        config: RunnableConfig,
    ) -> QueryState:
        _emit(config, {"stage": "generating"})
        started = time.perf_counter()
        errors = state.get("validation_errors") or []
        prompt = build_prompt(
            state["question"],
            state.get("evidence", []),
            max_context_chars=settings.max_context_chars,
            repair_note="; ".join(errors) if errors else None,
        )
        _emit(config, {"delta_reset": True})

        def on_delta(text: str) -> None:
            if text:
                _emit(config, {"delta": text})

        raw = await generate(prompt.system_prompt, prompt.user_prompt, on_delta)
        elapsed = int((time.perf_counter() - started) * 1000)
        timings = dict(state.get("timings", {}))
        timings["generation_ms"] = timings.get("generation_ms", 0) + elapsed
        return {"draft_raw": raw, "timings": timings}

    async def validate_node(
        state: QueryState,
        config: RunnableConfig,
    ) -> QueryState:
        _emit(config, {"stage": "validating_answer"})
        started = time.perf_counter()
        chunks = state.get("evidence", [])
        labels = _labels(chunks)
        outcome = validate_answer(
            state.get("draft_raw", ""),
            set(labels),
            state["question"],
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        timings = dict(state.get("timings", {}))
        timings["validation_ms"] = elapsed

        if outcome.valid and not outcome.abstained:
            citations = assemble_citations(outcome.citation_labels, labels)
            return {
                "answer": outcome.answer,
                "grounded": True,
                "abstained": False,
                "citations": citations,
                "cited_labels": list(outcome.citation_labels),
                "validation_errors": [],
                "should_retry": False,
                "timings": timings,
            }
        if outcome.valid and outcome.abstained:
            return {
                "answer": outcome.answer,
                "grounded": False,
                "abstained": True,
                "citations": [],
                "cited_labels": [],
                "validation_errors": [],
                "should_retry": False,
                "timings": timings,
            }

        reason = outcome.reason or "answer failed citation validation"
        retries = int(state.get("retry_count", 0))
        if retries < settings.graph_max_retries:
            return {
                "validation_errors": [reason],
                "retry_count": retries + 1,
                "should_retry": True,
                "timings": timings,
            }
        return {
            "validation_errors": [reason],
            "should_retry": False,
            "timings": timings,
        }

    def route_after_validate(state: QueryState) -> str:
        if state.get("grounded") and not state.get("abstained"):
            return "done"
        if state.get("should_retry"):
            return "generate"
        return "abstain"

    async def abstain_node(
        state: QueryState,
        config: RunnableConfig,
    ) -> QueryState:
        _emit(config, {"stage": "abstained"})
        return {
            "answer": abstention_message(state["question"]),
            "grounded": False,
            "abstained": True,
            "citations": [],
            "cited_labels": [],
        }

    builder: StateGraph[QueryState, Any, Any, Any] = StateGraph(QueryState)
    builder.add_node("retrieve", retrieve_node)
    builder.add_node("generate", generate_node)
    builder.add_node("validate", validate_node)
    builder.add_node("abstain", abstain_node)
    builder.add_edge(START, "retrieve")
    builder.add_conditional_edges(
        "retrieve",
        route_evidence,
        {"generate": "generate", "abstain": "abstain"},
    )
    builder.add_edge("generate", "validate")
    builder.add_conditional_edges(
        "validate",
        route_after_validate,
        {"generate": "generate", "abstain": "abstain", "done": END},
    )
    builder.add_edge("abstain", END)
    return builder.compile()
