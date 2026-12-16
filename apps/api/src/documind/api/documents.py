"""Document and job endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from documind.api.deps import CurrentUser, RateLimited, get_document_service
from documind.application.documents import DocumentService
from documind.domain.document import (
    Document,
    DocumentDetail,
    DocumentUploadResponse,
    JobStatus,
    SignedSourceResponse,
)

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["documents"])
jobs_router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/jobs", tags=["jobs"])


@router.get("/documents", response_model=list[Document])
async def list_documents(
    workspace_id: UUID,
    user: CurrentUser,
    service: Annotated[DocumentService, Depends(get_document_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> list[Document]:
    return await service.list_documents(
        workspace_id,
        user.id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_document(
    workspace_id: UUID,
    user: CurrentUser,
    _rate: RateLimited,
    service: Annotated[DocumentService, Depends(get_document_service)],
    file: Annotated[UploadFile, File(...)],
) -> DocumentUploadResponse:
    document, job_id = await service.upload(
        workspace_id,
        user.id,
        file.filename or "Untitled",
        file,
    )
    return DocumentUploadResponse(document=document, job_id=job_id)


@router.get("/documents/{document_id}", response_model=DocumentDetail)
async def get_document(
    workspace_id: UUID,
    document_id: UUID,
    user: CurrentUser,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> DocumentDetail:
    return await service.get_document(workspace_id, user.id, document_id)


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_document(
    workspace_id: UUID,
    document_id: UUID,
    user: CurrentUser,
    _rate: RateLimited,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> Response:
    await service.delete_document(workspace_id, user.id, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/documents/{document_id}/retry",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_document(
    workspace_id: UUID,
    document_id: UUID,
    user: CurrentUser,
    _rate: RateLimited,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> DocumentUploadResponse:
    document, job_id = await service.retry_document(workspace_id, user.id, document_id)
    return DocumentUploadResponse(document=document, job_id=job_id)


@router.get("/documents/{document_id}/source", response_model=SignedSourceResponse)
async def get_document_source(
    workspace_id: UUID,
    document_id: UUID,
    user: CurrentUser,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> SignedSourceResponse:
    return await service.get_source(workspace_id, user.id, document_id)


@jobs_router.get("/{job_id}", response_model=JobStatus)
async def get_job(
    workspace_id: UUID,
    job_id: UUID,
    user: CurrentUser,
    service: Annotated[DocumentService, Depends(get_document_service)],
) -> JobStatus:
    return await service.get_job_status(workspace_id, user.id, job_id)
