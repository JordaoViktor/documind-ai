"""Bounded text extraction preserving page references."""

import re
from dataclasses import dataclass, field
from pathlib import Path

import pypdf
from pypdf import PdfReader

from documind.rag.errors import IngestionError
from documind.settings import Settings

PDF_MIME = "application/pdf"
TEXT_MIME = "text/plain"
MARKDOWN_MIME = "text/markdown"
SUPPORTED_MIMES = {PDF_MIME, TEXT_MIME, MARKDOWN_MIME}
MIN_PDF_TEXT_CHARS = 20


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    page_number: int | None
    text: str


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    pages: list[ExtractedPage]
    metadata: dict[str, object] = field(default_factory=dict)


def normalize_text(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    normalized = re.sub(r"[ \t]+", " ", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def extract_document(path: Path, mime_type: str, settings: Settings) -> ExtractedDocument:
    if mime_type == PDF_MIME:
        return _extract_pdf(path, settings)
    if mime_type in {TEXT_MIME, MARKDOWN_MIME}:
        return _extract_plain_text(path, settings)
    raise IngestionError("unsupported_file_type", retryable=False)


def _extract_pdf(path: Path, settings: Settings) -> ExtractedDocument:
    try:
        reader = PdfReader(str(path))
    except Exception as exc:  # pypdf raises several parser-specific errors
        raise IngestionError("invalid_pdf", retryable=False) from exc

    if reader.is_encrypted:
        raise IngestionError("encrypted_pdf", retryable=False)

    try:
        page_count = len(reader.pages)
    except Exception as exc:
        raise IngestionError("invalid_pdf", retryable=False) from exc

    if page_count < 1:
        raise IngestionError("invalid_pdf", retryable=False)
    if page_count > settings.max_pdf_pages:
        raise IngestionError("too_many_pages", retryable=False)

    pages: list[ExtractedPage] = []
    total_chars = 0
    empty_pages = 0
    for index, page in enumerate(reader.pages, start=1):
        try:
            raw_text = page.extract_text() or ""
        except Exception as exc:
            raise IngestionError("invalid_pdf", retryable=False) from exc
        text = normalize_text(raw_text)
        if not text:
            empty_pages += 1
            continue
        total_chars += len(text)
        if total_chars > settings.max_extracted_chars:
            raise IngestionError("extraction_limit_exceeded", retryable=False)
        pages.append(ExtractedPage(page_number=index, text=text))

    if total_chars < MIN_PDF_TEXT_CHARS and settings.ocr_enabled:
        ocr_document = _extract_pdf_ocr(path, settings)
        if ocr_document is not None:
            return ocr_document

    if total_chars < MIN_PDF_TEXT_CHARS:
        raise IngestionError("scan_only_pdf", retryable=False)

    return ExtractedDocument(
        pages=pages,
        metadata={
            "extractor": "pypdf",
            "extractor_version": pypdf.__version__,
            "page_count": page_count,
            "empty_pages": empty_pages,
            "char_count": total_chars,
        },
    )


def _extract_pdf_ocr(path: Path, settings: Settings) -> ExtractedDocument | None:
    try:
        import pypdfium2  # type: ignore[import-untyped]
        import pytesseract  # type: ignore[import-untyped]
    except ImportError:
        return None
    try:
        pdf = pypdfium2.PdfDocument(str(path))
    except Exception:
        return None
    pages: list[ExtractedPage] = []
    total_chars = 0
    page_count = len(pdf)
    if page_count > settings.max_pdf_pages:
        raise IngestionError("too_many_pages", retryable=False)
    try:
        for index in range(page_count):
            page = pdf[index]
            bitmap = page.render(scale=2.5)
            image = bitmap.to_pil()
            try:
                raw_text = pytesseract.image_to_string(image, lang=settings.ocr_language)
            except pytesseract.TesseractNotFoundError:
                return None
            except Exception:
                return None
            text = normalize_text(raw_text)
            if not text:
                continue
            total_chars += len(text)
            if total_chars > settings.max_extracted_chars:
                raise IngestionError("extraction_limit_exceeded", retryable=False)
            pages.append(ExtractedPage(page_number=index + 1, text=text))
    except IngestionError:
        raise
    except Exception:
        return None
    if total_chars < MIN_PDF_TEXT_CHARS:
        return None
    return ExtractedDocument(
        pages=pages,
        metadata={
            "extractor": "pypdf+ocr",
            "ocr_language": settings.ocr_language,
            "page_count": page_count,
            "empty_pages": page_count - len(pages),
            "char_count": total_chars,
        },
    )


def _extract_plain_text(path: Path, settings: Settings) -> ExtractedDocument:
    raw = path.read_bytes()
    if b"\x00" in raw:
        raise IngestionError("invalid_text", retryable=False)
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IngestionError("unsupported_encoding", retryable=False) from exc

    if len(decoded) > settings.max_extracted_chars:
        raise IngestionError("extraction_limit_exceeded", retryable=False)
    text = normalize_text(decoded)
    if not text:
        raise IngestionError("empty_document", retryable=False)

    return ExtractedDocument(
        pages=[ExtractedPage(page_number=None, text=text)],
        metadata={
            "extractor": "text",
            "char_count": len(text),
            "page_count": None,
        },
    )
