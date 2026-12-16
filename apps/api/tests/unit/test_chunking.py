"""Chunking tests: pages, overlap and chunk indices."""

from documind.rag.chunking import chunk_document
from documind.rag.extraction import ExtractedDocument, ExtractedPage
from documind.settings import Settings


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {"chunk_size_tokens": 50, "chunk_overlap_tokens": 10}
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_single_page_respects_size_and_overlap() -> None:
    words = [f"word{i}" for i in range(120)]
    extracted = ExtractedDocument(
        pages=[ExtractedPage(page_number=1, text=" ".join(words))],
        metadata={},
    )
    chunks = chunk_document(extracted, _settings())
    assert len(chunks) == 3
    assert [chunk.chunk_index for chunk in chunks] == [0, 1, 2]
    assert all(chunk.page_start == 1 and chunk.page_end == 1 for chunk in chunks)
    first_tokens = chunks[0].text.split()
    second_tokens = chunks[1].text.split()
    assert first_tokens[-10:] == second_tokens[:10]
    assert chunks[-1].token_count == 40


def test_pages_are_never_mixed() -> None:
    extracted = ExtractedDocument(
        pages=[
            ExtractedPage(page_number=1, text="alpha beta gamma delta"),
            ExtractedPage(page_number=2, text="epsilon zeta eta theta"),
        ],
        metadata={},
    )
    chunks = chunk_document(extracted, _settings())
    assert len(chunks) == 2
    assert chunks[0].page_start == 1 and chunks[0].page_end == 1
    assert "epsilon" not in chunks[0].text
    assert chunks[1].page_start == 2 and chunks[1].page_end == 2


def test_plain_text_pages_have_null_page_references() -> None:
    extracted = ExtractedDocument(
        pages=[ExtractedPage(page_number=None, text="plain text document")],
        metadata={},
    )
    chunks = chunk_document(extracted, _settings())
    assert len(chunks) == 1
    assert chunks[0].page_start is None
    assert chunks[0].page_end is None
