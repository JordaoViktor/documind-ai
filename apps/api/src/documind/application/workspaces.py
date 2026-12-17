"""Workspace use cases."""

import asyncio
from uuid import UUID

from documind.api.errors import AppError, ForbiddenError, NotFoundError
from documind.application.ports import UploadStorage, WorkspaceRepository
from documind.domain.workspace import Role, Workspace
from documind.infrastructure.storage import StorageError
from documind.settings import Settings


class WorkspaceService:
    def __init__(
        self,
        repository: WorkspaceRepository,
        storage: UploadStorage,
        settings: Settings,
    ) -> None:
        self._repository = repository
        self._storage = storage
        self._settings = settings

    async def list_workspaces(self) -> list[Workspace]:
        return await self._repository.list_for_current_user()

    async def create_workspace(self, name: str) -> Workspace:
        return await self._repository.create_for_current_user(name)

    async def delete_workspace(self, workspace_id: UUID, user_id: UUID) -> None:
        role = await self._repository.get_membership_role(workspace_id, user_id)
        if role is None:
            raise NotFoundError("Workspace not found")
        if role is not Role.OWNER:
            raise ForbiddenError("Only workspace owners can delete a workspace")
        result = await self._repository.begin_deletion(workspace_id)
        if not result.get("ok"):
            error = str(result.get("error", "unknown"))
            if error in {"not_found", "unauthorized"}:
                raise NotFoundError("Workspace not found")
            if error == "forbidden":
                raise ForbiddenError("Only workspace owners can delete a workspace")
            raise AppError(502, "workspace_delete_failed", "Could not start workspace deletion")
        raw_keys = result.get("storage_keys", [])
        keys = [str(key) for key in raw_keys] if isinstance(raw_keys, list) else []
        if keys:
            try:
                await asyncio.to_thread(self._storage.delete_objects, keys)
            except StorageError as exc:
                raise AppError(
                    502,
                    "storage_delete_failed",
                    "Could not remove stored files; workspace deletion remains pending",
                ) from exc
        await self._repository.delete_workspace(workspace_id)
