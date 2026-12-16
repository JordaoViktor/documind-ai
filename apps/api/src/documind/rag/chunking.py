"""Deterministic page-aware chunking with overlap."""

import re
from dataclasses import dataclass

from documind.rag.errors import IngestionError
from documind.rag.extraction import ExtractedDocument
from documind.settings import Settings

TOKEN_PATTERN = re.compile(r"\S+")


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    chunk_index: int
    page_start: int | None
    page_end: int | None
    text: str
    token_count: int


def _chunk_page(
    text: str,
    *,
    page_number: int | None,
    start_index: int,
    size: int,
    overlap: int,
) -> list[ChunkDraft]:
    spans = list(TOKEN_PATTERN.finditer(text))
    if not spans:
        return []
    step = size - overlap
    if step <= 0:
        raise ValueError("chunk overlap must be smaller than chunk size")

    chunks: list[ChunkDraft] = []
    cursor = 0
    next_index = start_index
    while cursor < len(spans):
        end = min(cursor + size, len(spans))
        start_char = spans[cursor].start()
        end_char = spans[end - 1].end()
        chunk_text = text[start_char:end_char].strip()
        if chunk_text:
            chunks.append(
                ChunkDraft(
                    chunk_index=next_index,
                    page_start=page_number,
                    page_end=page_number,
                    text=chunk_text,
                    token_count=end - cursor,
                )
            )
            next_index += 1
        if end >= len(spans):
            break
        cursor += step
    return chunks


def chunk_document(extracted: ExtractedDocument, settings: Settings) -> list[ChunkDraft]:
    chunks: list[ChunkDraft] = []
    for page in extracted.pages:
        page_chunks = _chunk_page(
            page.text,
            page_number=page.page_number,
            start_index=len(chunks),
            size=settings.chunk_size_tokens,
            overlap=settings.chunk_overlap_tokens,
        )
        chunks.extend(page_chunks)

    if not chunks:
        is_pdf = any(page.page_number is not None for page in extracted.pages)
        raise IngestionError("scan_only_pdf" if is_pdf else "empty_document", retryable=False)
    return chunks
