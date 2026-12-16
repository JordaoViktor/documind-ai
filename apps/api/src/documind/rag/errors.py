"""Extraction and chunking error types."""


class IngestionError(Exception):
    """Safe, classified ingestion failure. Messages must not include document content."""

    def __init__(self, code: str, *, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
