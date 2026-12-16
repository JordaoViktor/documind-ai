"""Document use cases: upload, listing, retry, deletion and source links."""

import asyncio
import contextlib
import hashlib
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Protocol
from uuid import UUID

from documind.api.errors import AppError, ForbiddenError, NotFoundError, UpstreamError
from documind.application.ports import DocumentRepository, UploadStorage
from documind.domain.document import (
    Document,
    DocumentDetail,
    DocumentStatus,
    JobStatus,
    SignedSourceResponse,
)
from documind.domain.workspace import Role, can_write_documents
from documind.infrastructure.storage import StorageError
from documind.rag.errors import IngestionError
from documind.rag.extraction import (
    MARKDOWN_MIME,
    PDF_MIME,
    TEXT_MIME,
    extract_document,
)
from documind.settings import Settings

EXTENSION_MIME = {
    ".pdf": PDF_MIME,
    ".txt": TEXT_MIME,
    ".md": MARKDOWN_MIME,
}
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
SOURCE_URL_TTL_SECONDS = 60


class AsyncChunkReader(Protocol):
    async def read(self, size: int) -> bytes: ...


def _safe_title(filename: str) -> tuple[str, str]:
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    base = CONTROL_CHARS.sub("", base).strip()
    if not base:
        base = "Untitled"
    extension = Path(base).suffix.lower()
    stem = Path(base).stem.strip() or "Untitled"
    title = stem[:255]
    return title, extension


class DocumentService:
    def __init__(
        self,
        repository: DocumentRepository,
        storage: UploadStorage,
        settings: Settings,
    ) -> None:
        self._repository = repository
        self._storage = storage
        self._settings = settings

    async def _membership(self, workspace_id: UUID, user_id: UUID) -> Role:
        role = await self._repository.get_membership_role(workspace_id, user_id)
        if role is None:
            raise NotFoundError("Workspace not found")
        return role

    async def list_documents(
        self,
        workspace_id: UUID,
        user_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> list[Document]:
        await self._membership(workspace_id, user_id)
        return await self._repository.list_documents(workspace_id, limit=limit, offset=offset)

    async def get_document(
        self,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> DocumentDetail:
        await self._membership(workspace_id, user_id)
        document = await self._repository.get_document(workspace_id, document_id)
        if document is None:
            raise NotFoundError("Document not found")
        latest_job = await self._repository.get_latest_document_job(document_id)
        return DocumentDetail(document=document, latest_job=latest_job)

    async def upload(
        self,
        workspace_id: UUID,
        user_id: UUID,
        filename: str,
        reader: AsyncChunkReader,
    ) -> tuple[Document, UUID]:
        role = await self._membership(workspace_id, user_id)
        if not can_write_documents(role):
            raise ForbiddenError("Viewers cannot upload documents")

        title, extension = _safe_title(filename)
        mime_type = EXTENSION_MIME.get(extension)
        if mime_type is None:
            raise AppError(
                415,
                "unsupported_file_type",
                "Only PDF, TXT and Markdown files are supported",
            )

        tmp_dir = Path(tempfile.mkdtemp(prefix="documind-upload-"))
        temp_path = tmp_dir / f"source{extension}"
        digest = hashlib.sha256()
        size_bytes = 0
        try:
            with temp_path.open("wb") as handle:
                while True:
                    chunk = await reader.read(1024 * 1024)
                    if not chunk:
                        break
                    size_bytes += len(chunk)
                    if size_bytes > self._settings.max_upload_bytes:
                        raise AppError(413, "file_too_large", "Upload exceeds the size limit")
                    digest.update(chunk)
                    await asyncio.to_thread(handle.write, chunk)

            if size_bytes == 0:
                raise AppError(422, "empty_file", "Uploaded file is empty")

            if mime_type == PDF_MIME:
                with temp_path.open("rb") as check_handle:
                    header = check_handle.read(5)
                if header != b"%PDF-":
                    raise AppError(415, "unsupported_file_type", "File is not a valid PDF")

            try:
                await asyncio.to_thread(extract_document, temp_path, mime_type, self._settings)
            except IngestionError as exc:
                raise AppError(422, exc.code, "Document could not be accepted") from exc

            sha256 = digest.hexdigest()
            document_id = uuid.uuid4()
            version_id = uuid.uuid4()
            storage_key = f"{workspace_id}/{document_id}/{version_id}/original{extension}"
            created = await self._repository.insert_document(
                {
                    "id": str(document_id),
                    "workspace_id": str(workspace_id),
                    "uploaded_by": str(user_id),
                    "title": title,
                    "storage_key": storage_key,
                    "mime_type": mime_type,
                    "size_bytes": size_bytes,
                    "sha256": sha256,
                    "status": DocumentStatus.UPLOADED.value,
                }
            )
            try:
                await self._repository.insert_version(
                    {
                        "id": str(version_id),
                        "workspace_id": str(workspace_id),
                        "document_id": str(document_id),
                        "version": 1,
                    }
                )
            except Exception:
                await self._cleanup_record(workspace_id, document_id)
                raise

            try:
                await asyncio.to_thread(
                    self._storage.upload_from_file,
                    storage_key,
                    temp_path,
                    mime_type,
                )
            except (UpstreamError, StorageError) as exc:
                await self._cleanup_stored(workspace_id, document_id, storage_key)
                if isinstance(exc, AppError):
                    raise
                raise UpstreamError("Could not store the uploaded file") from exc

            enqueued = await self._repository.enqueue_ingestion(
                document_id,
                version_id,
                f"upload:{document_id}:1",
            )
            if not enqueued.get("ok"):
                await self._cleanup_stored(workspace_id, document_id, storage_key)
                raise self._enqueue_error(str(enqueued.get("error", "unknown")))
            job_id = UUID(str(enqueued["job_id"]))
            document = await self._repository.get_document(workspace_id, document_id)
            return (document or created), job_id
        finally:
            await asyncio.to_thread(shutil.rmtree, tmp_dir, True)

    async def _cleanup_record(self, workspace_id: UUID, document_id: UUID) -> None:
        try:
            await self._repository.delete_document(workspace_id, document_id)
        except AppError:
            return

    async def _cleanup_stored(
        self,
        workspace_id: UUID,
        document_id: UUID,
        storage_key: str,
    ) -> None:
        with contextlib.suppress(StorageError):
            await asyncio.to_thread(self._storage.delete_object, storage_key)
        await self._cleanup_record(workspace_id, document_id)

    @staticmethod
    def _enqueue_error(error: str) -> AppError:
        if error == "not_found":
            return NotFoundError("Document not found")
        if error == "deleting":
            return AppError(409, "document_deleting", "Document is being deleted")
        return UpstreamError("Could not enqueue document processing")

    async def retry_document(
        self,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> tuple[Document, UUID]:
        role = await self._membership(workspace_id, user_id)
        if not can_write_documents(role):
            raise ForbiddenError("Viewers cannot retry documents")
        result = await self._repository.retry_document_ingestion(document_id)
        if not result.get("ok"):
            error = str(result.get("error", "unknown"))
            if error == "not_found":
                raise NotFoundError("Document not found")
            if error == "deleting":
                raise AppError(409, "document_deleting", "Document is being deleted")
            if error == "not_failed":
                raise AppError(409, "document_not_failed", "Only failed documents can be retried")
            raise AppError(409, "retry_not_allowed", "Document cannot be retried")
        document = await self._repository.get_document(workspace_id, document_id)
        if document is None:
            raise NotFoundError("Document not found")
        return document, UUID(str(result["job_id"]))

    async def delete_document(
        self,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> None:
        role = await self._membership(workspace_id, user_id)
        if not can_write_documents(role):
            raise ForbiddenError("Viewers cannot delete documents")
        result = await self._repository.begin_document_deletion(document_id)
        if not result.get("ok"):
            error = str(result.get("error", "unknown"))
            if error == "not_found":
                raise NotFoundError("Document not found")
            if error == "forbidden":
                raise ForbiddenError("Access denied")
            raise UpstreamError("Could not start document deletion")
        if str(result.get("workspace_id")) != str(workspace_id):
            raise NotFoundError("Document not found")
        storage_key = str(result["storage_key"])
        try:
            await asyncio.to_thread(self._storage.delete_object, storage_key)
        except StorageError as exc:
            raise AppError(
                502,
                "storage_delete_failed",
                "Could not remove stored file; deletion remains pending",
            ) from exc
        await self._repository.delete_document(workspace_id, document_id)

    async def get_source(
        self,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> SignedSourceResponse:
        await self._membership(workspace_id, user_id)
        storage_key = await self._repository.get_storage_key(workspace_id, document_id)
        if storage_key is None:
            raise NotFoundError("Document not found")
        try:
            url = await asyncio.to_thread(
                self._storage.signed_url,
                storage_key,
                SOURCE_URL_TTL_SECONDS,
            )
        except UpstreamError:
            raise
        except Exception as exc:
            raise UpstreamError("Could not create source link") from exc
        return SignedSourceResponse(url=url, expires_in=SOURCE_URL_TTL_SECONDS)

    async def get_job_status(
        self,
        workspace_id: UUID,
        user_id: UUID,
        job_id: UUID,
    ) -> JobStatus:
        await self._membership(workspace_id, user_id)
        job = await self._repository.get_ingestion_job(job_id)
        if job is None or job.workspace_id != workspace_id:
            raise NotFoundError("Job not found")
        return job
