"""Extraction validation tests using synthetic fixtures and generated PDFs."""

import shutil
from pathlib import Path

import pytest
from pypdf import PdfWriter

from documind.rag.errors import IngestionError
from documind.rag.extraction import MARKDOWN_MIME, PDF_MIME, extract_document
from documind.settings import Settings

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURES = REPO_ROOT / "fixtures" / "synthetic"


def test_extracts_synthetic_pdf_with_page_numbers() -> None:
    result = extract_document(FIXTURES / "leave_policy_en.pdf", PDF_MIME, Settings())
    assert [page.page_number for page in result.pages] == [1, 2]
    assert "25 days" in (result.pages[0].text)
    assert "16 weeks" in (result.pages[1].text)
    assert result.metadata["page_count"] == 2
    assert result.metadata["extractor"] == "pypdf"


def test_blank_pdf_is_rejected_as_scan_only(tmp_path: Path) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    path = tmp_path / "blank.pdf"
    with path.open("wb") as handle:
        writer.write(handle)
    with pytest.raises(IngestionError) as exc:
        extract_document(path, PDF_MIME, Settings())
    assert exc.value.code == "scan_only_pdf"
    assert exc.value.retryable is False


def test_encrypted_pdf_is_rejected(tmp_path: Path) -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret")
    path = tmp_path / "encrypted.pdf"
    with path.open("wb") as handle:
        writer.write(handle)
    with pytest.raises(IngestionError) as exc:
        extract_document(path, PDF_MIME, Settings())
    assert exc.value.code == "encrypted_pdf"


def test_page_limit_is_enforced(tmp_path: Path) -> None:
    source = (FIXTURES / "leave_policy_en.pdf").read_bytes()
    path = tmp_path / "two-pages.pdf"
    path.write_bytes(source)
    with pytest.raises(IngestionError) as exc:
        extract_document(path, PDF_MIME, Settings(max_pdf_pages=1))
    assert exc.value.code == "too_many_pages"


def test_markdown_fixture_extracts_as_single_text_page() -> None:
    result = extract_document(
        FIXTURES / "remote_work_policy.md",
        MARKDOWN_MIME,
        Settings(),
    )
    assert len(result.pages) == 1
    assert result.pages[0].page_number is None
    assert "three days" in result.pages[0].text


def test_invalid_utf8_text_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "bad.txt"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(IngestionError) as exc:
        extract_document(path, "text/plain", Settings())
    assert exc.value.code in {"invalid_text", "unsupported_encoding"}


def test_empty_text_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "empty.txt"
    path.write_text("   \n\n", encoding="utf-8")
    with pytest.raises(IngestionError) as exc:
        extract_document(path, "text/plain", Settings())
    assert exc.value.code == "empty_document"


def test_scanned_pdf_uses_ocr_when_available() -> None:
    if shutil.which("tesseract") is None:
        pytest.skip("tesseract binary not installed")
    pytest.importorskip("pypdfium2")
    pytest.importorskip("pytesseract")
    result = extract_document(
        FIXTURES / "scanned_leave_en.pdf",
        PDF_MIME,
        Settings(ocr_enabled=True),
    )
    assert result.metadata["extractor"] == "pypdf+ocr"
    with pytest.raises(IngestionError) as exc:
        extract_document(
            FIXTURES / "scanned_leave_en.pdf",
            PDF_MIME,
            Settings(ocr_enabled=False),
        )
    assert exc.value.code == "scan_only_pdf"
    assert "12" in result.pages[0].text
