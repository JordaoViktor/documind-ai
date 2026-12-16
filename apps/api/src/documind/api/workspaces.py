"""Workspace endpoints. All operations run with the caller JWT under RLS."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from documind.api.deps import CurrentUser, RateLimited, get_workspace_service
from documind.application.workspaces import WorkspaceService
from documind.domain.workspace import Workspace, WorkspaceCreate

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


@router.get("", response_model=list[Workspace])
async def list_workspaces(
    _user: CurrentUser,
    service: Annotated[WorkspaceService, Depends(get_workspace_service)],
) -> list[Workspace]:
    return await service.list_workspaces()


@router.post("", response_model=Workspace, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    payload: WorkspaceCreate,
    _user: CurrentUser,
    _rate: RateLimited,
    service: Annotated[WorkspaceService, Depends(get_workspace_service)],
) -> Workspace:
    return await service.create_workspace(payload.name)
