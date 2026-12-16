"""Workspace use cases."""

from documind.application.ports import WorkspaceRepository
from documind.domain.workspace import Workspace


class WorkspaceService:
    def __init__(self, repository: WorkspaceRepository) -> None:
        self._repository = repository

    async def list_workspaces(self) -> list[Workspace]:
        return await self._repository.list_for_current_user()

    async def create_workspace(self, name: str) -> Workspace:
        return await self._repository.create_for_current_user(name)
