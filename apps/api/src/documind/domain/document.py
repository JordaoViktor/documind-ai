"""Document entities and status rules."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    DELETING = "deleting"


class JobState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_JOB_STATES = {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}


class Document(BaseModel):
    id: UUID
    workspace_id: UUID
    uploaded_by: UUID
    title: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: DocumentStatus
    active_version: int | None
    safe_error_code: str | None = None
    created_at: datetime
    updated_at: datetime


class JobStatus(BaseModel):
    id: UUID
    workspace_id: UUID
    document_id: UUID
    version_id: UUID
    state: JobState
    attempts: int
    max_attempts: int
    stage: str
    progress: dict[str, object] = Field(default_factory=dict)
    safe_error_code: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentUploadResponse(BaseModel):
    document: Document
    job_id: UUID


class DocumentDetail(BaseModel):
    document: Document
    latest_job: JobStatus | None = None


class SignedSourceResponse(BaseModel):
    url: str
    expires_in: int
