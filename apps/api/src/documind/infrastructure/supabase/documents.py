"""Supabase PostgREST document/job repository using caller JWT (RLS enforced)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from documind.api.errors import UpstreamError
from documind.domain.document import Document, DocumentStatus, JobStatus
from documind.domain.workspace import Role
from documind.infrastructure.supabase.rest import SupabaseRestClient

DOCUMENT_COLUMNS = (
    "id,workspace_id,uploaded_by,title,mime_type,size_bytes,sha256,status,"
    "active_version,safe_error_code,created_at,updated_at"
)


def _parse_datetime(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def parse_document(row: dict[str, Any]) -> Document:
    return Document(
        id=UUID(str(row["id"])),
        workspace_id=UUID(str(row["workspace_id"])),
        uploaded_by=UUID(str(row["uploaded_by"])),
        title=str(row["title"]),
        mime_type=str(row["mime_type"]),
        size_bytes=int(row["size_bytes"]),
        sha256=str(row["sha256"]),
        status=DocumentStatus(str(row["status"])),
        active_version=(
            int(row["active_version"]) if row.get("active_version") is not None else None
        ),
        safe_error_code=(
            str(row["safe_error_code"]) if row.get("safe_error_code") is not None else None
        ),
        created_at=_parse_datetime(row["created_at"]),
        updated_at=_parse_datetime(row["updated_at"]),
    )


def parse_job(row: dict[str, Any]) -> JobStatus:
    progress = row.get("progress")
    return JobStatus(
        id=UUID(str(row["id"])),
        workspace_id=UUID(str(row["workspace_id"])),
        document_id=UUID(str(row["document_id"])),
        version_id=UUID(str(row["version_id"])),
        state=row["state"],
        attempts=int(row["attempts"]),
        max_attempts=int(row["max_attempts"]),
        stage=str(row["stage"]),
        progress=progress if isinstance(progress, dict) else {},
        safe_error_code=(
            str(row["safe_error_code"]) if row.get("safe_error_code") is not None else None
        ),
        created_at=_parse_datetime(row["created_at"]),
        updated_at=_parse_datetime(row["updated_at"]),
    )


class SupabaseDocumentRepository:
    def __init__(self, client: SupabaseRestClient) -> None:
        self._client = client

    async def get_membership_role(self, workspace_id: UUID, user_id: UUID) -> Role | None:
        rows = await self._client.request(
            "GET",
            "/workspace_members",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "user_id": f"eq.{user_id}",
                "select": "role",
                "limit": "1",
            },
        )
        if not isinstance(rows, list) or not rows:
            return None
        try:
            return Role(str(rows[0]["role"]))
        except ValueError:
            return None

    async def list_documents(
        self,
        workspace_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> list[Document]:
        rows = await self._client.request(
            "GET",
            "/documents",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "select": DOCUMENT_COLUMNS,
                "order": "created_at.desc",
                "limit": str(limit),
                "offset": str(offset),
            },
        )
        if not isinstance(rows, list):
            raise UpstreamError("Unexpected response from data service")
        return [parse_document(row) for row in rows]

    async def insert_document(self, payload: dict[str, Any]) -> Document:
        rows = await self._client.request(
            "POST",
            "/documents",
            json=payload,
            prefer="return=representation",
        )
        if not isinstance(rows, list) or not rows:
            raise UpstreamError("Could not create document record")
        return parse_document(rows[0])

    async def insert_version(self, payload: dict[str, Any]) -> None:
        await self._client.request(
            "POST",
            "/document_versions",
            json=payload,
            prefer="return=minimal",
        )

    async def get_document(self, workspace_id: UUID, document_id: UUID) -> Document | None:
        rows = await self._client.request(
            "GET",
            "/documents",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "id": f"eq.{document_id}",
                "select": DOCUMENT_COLUMNS,
                "limit": "1",
            },
        )
        if not isinstance(rows, list) or not rows:
            return None
        return parse_document(rows[0])

    async def get_storage_key(self, workspace_id: UUID, document_id: UUID) -> str | None:
        rows = await self._client.request(
            "GET",
            "/documents",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "id": f"eq.{document_id}",
                "select": "storage_key",
                "limit": "1",
            },
        )
        if not isinstance(rows, list) or not rows:
            return None
        return str(rows[0]["storage_key"])

    async def delete_document(self, workspace_id: UUID, document_id: UUID) -> None:
        await self._client.request(
            "DELETE",
            "/documents",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "id": f"eq.{document_id}",
            },
            prefer="return=minimal",
        )

    async def update_document(
        self,
        workspace_id: UUID,
        document_id: UUID,
        payload: dict[str, Any],
    ) -> None:
        await self._client.request(
            "PATCH",
            "/documents",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "id": f"eq.{document_id}",
            },
            json=payload,
            prefer="return=minimal",
        )

    async def enqueue_ingestion(
        self,
        document_id: UUID,
        version_id: UUID,
        idempotency_key: str,
    ) -> dict[str, Any]:
        result = await self._client.request(
            "POST",
            "/rpc/enqueue_ingestion",
            json={
                "p_document_id": str(document_id),
                "p_version_id": str(version_id),
                "p_idempotency_key": idempotency_key,
            },
        )
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected ingestion response")
        return result

    async def retry_document_ingestion(self, document_id: UUID) -> dict[str, Any]:
        result = await self._client.request(
            "POST",
            "/rpc/retry_document_ingestion",
            json={"p_document_id": str(document_id)},
        )
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected retry response")
        return result

    async def begin_document_deletion(self, document_id: UUID) -> dict[str, Any]:
        result = await self._client.request(
            "POST",
            "/rpc/begin_document_deletion",
            json={"p_document_id": str(document_id)},
        )
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected deletion response")
        return result

    async def get_ingestion_job(self, job_id: UUID) -> JobStatus | None:
        result = await self._client.request(
            "POST",
            "/rpc/get_ingestion_job",
            json={"p_job_id": str(job_id)},
        )
        if result is None:
            return None
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected job response")
        return parse_job(result)

    async def get_latest_document_job(self, document_id: UUID) -> JobStatus | None:
        result = await self._client.request(
            "POST",
            "/rpc/get_latest_document_job",
            json={"p_document_id": str(document_id)},
        )
        if result is None:
            return None
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected job response")
        return parse_job(result)
