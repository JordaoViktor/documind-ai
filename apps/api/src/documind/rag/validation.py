"""Structured answer parsing, citation validation and abstention wording."""

import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from documind.rag.prompts import RetrievedChunk

CITATION_MARKER = re.compile(r"\[(S\d+)\]")
INLINE_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class LLMAnswerPayload(BaseModel):
    answer: str = Field(min_length=1, max_length=40000)
    citations: list[str] = Field(default_factory=list)
    sufficient_evidence: bool = True


@dataclass(frozen=True, slots=True)
class ValidationOutcome:
    valid: bool
    reason: str | None
    answer: str = ""
    citation_labels: tuple[str, ...] = ()
    abstained: bool = False


def parse_llm_payload(raw: str) -> LLMAnswerPayload:
    cleaned = INLINE_CODE_FENCE.sub("", raw.strip()).strip()
    try:
        data: Any = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError("LLM response is not valid JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("LLM response must be a JSON object")
    try:
        return LLMAnswerPayload.model_validate(data)
    except ValidationError as exc:
        raise ValueError("LLM response does not match the answer schema") from exc


def validate_answer(
    raw: str,
    available_labels: set[str],
    question: str,
) -> ValidationOutcome:
    try:
        payload = parse_llm_payload(raw)
    except ValueError as exc:
        return ValidationOutcome(valid=False, reason=str(exc))

    if not payload.answer.strip():
        return ValidationOutcome(valid=False, reason="answer is empty")
    if re.search(r"\w", payload.answer) is None:
        return ValidationOutcome(valid=False, reason="answer is not substantive")
    if not payload.sufficient_evidence:
        return ValidationOutcome(
            valid=True,
            reason=None,
            answer=abstention_message(question),
            citation_labels=(),
            abstained=True,
        )

    citations = list(dict.fromkeys(payload.citations))
    if not citations:
        return ValidationOutcome(valid=False, reason="substantive answer is missing citations")

    unknown = [label for label in citations if label not in available_labels]
    if unknown:
        return ValidationOutcome(valid=False, reason="citation refers to unknown source")

    inline_labels = CITATION_MARKER.findall(payload.answer)
    inline_unknown = [label for label in inline_labels if label not in available_labels]
    if inline_unknown:
        return ValidationOutcome(valid=False, reason="inline citation refers to unknown source")
    if inline_labels and not set(inline_labels).issubset(set(citations)):
        return ValidationOutcome(
            valid=False,
            reason="inline citations must be included in declared citations",
        )

    return ValidationOutcome(
        valid=True,
        reason=None,
        answer=payload.answer.strip(),
        citation_labels=tuple(citations),
    )


def detect_language(question: str) -> str:
    lowered = question.lower()
    if any(char in lowered for char in "ãõçáéíóúâêô"):
        return "pt"
    portuguese_words = {
        "qual",
        "quais",
        "quanto",
        "quantos",
        "quantas",
        "como",
        "onde",
        "quando",
        "porque",
        "quem",
        "está",
        "são",
        "uma",
        "um",
        "dos",
        "das",
        "para",
        "sobre",
    }
    words = set(re.findall(r"[a-z]+", lowered))
    if len(words & portuguese_words) >= 1:
        return "pt"
    return "en"


def abstention_message(question: str) -> str:
    if detect_language(question) == "pt":
        return (
            "Não há evidências suficientes nos documentos selecionados "
            "para responder a essa pergunta."
        )
    return "There is insufficient evidence in the selected documents to answer this question."


def assemble_citations(
    labels: tuple[str, ...],
    chunks_by_label: dict[str, RetrievedChunk],
) -> list[dict[str, object]]:
    citations: list[dict[str, object]] = []
    for label in labels:
        chunk = chunks_by_label.get(label)
        if chunk is None:
            continue
        citations.append(
            {
                "label": label,
                "document_id": str(chunk.document_id),
                "document_title": chunk.document_title,
                "version": chunk.version,
                "version_id": str(chunk.version_id),
                "chunk_id": str(chunk.chunk_id),
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "excerpt": chunk.text[:2000],
            }
        )
    return citations
