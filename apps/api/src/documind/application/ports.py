"""Application ports."""

from typing import Any, Protocol
from uuid import UUID

from documind.domain.document import Document, JobStatus
from documind.domain.workspace import Role, Workspace


class WorkspaceRepository(Protocol):
    async def list_for_current_user(self) -> list[Workspace]: ...

    async def create_for_current_user(self, name: str) -> Workspace: ...


class DocumentRepository(Protocol):
    async def get_membership_role(self, workspace_id: UUID, user_id: UUID) -> Role | None: ...

    async def list_documents(
        self,
        workspace_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> list[Document]: ...

    async def insert_document(self, payload: dict[str, Any]) -> Document: ...

    async def insert_version(self, payload: dict[str, Any]) -> None: ...

    async def get_document(self, workspace_id: UUID, document_id: UUID) -> Document | None: ...

    async def get_storage_key(self, workspace_id: UUID, document_id: UUID) -> str | None: ...

    async def delete_document(self, workspace_id: UUID, document_id: UUID) -> None: ...

    async def update_document(
        self,
        workspace_id: UUID,
        document_id: UUID,
        payload: dict[str, Any],
    ) -> None: ...

    async def enqueue_ingestion(
        self,
        document_id: UUID,
        version_id: UUID,
        idempotency_key: str,
    ) -> dict[str, Any]: ...

    async def retry_document_ingestion(self, document_id: UUID) -> dict[str, Any]: ...

    async def begin_document_deletion(self, document_id: UUID) -> dict[str, Any]: ...

    async def get_ingestion_job(self, job_id: UUID) -> JobStatus | None: ...

    async def get_latest_document_job(self, document_id: UUID) -> JobStatus | None: ...


class UploadStorage(Protocol):
    def upload_from_file(self, key: str, path: Any, content_type: str) -> None: ...

    def delete_object(self, key: str) -> None: ...

    def signed_url(self, key: str, expires_in: int) -> str: ...
