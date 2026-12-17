"""Supabase PostgREST adapter using the caller's JWT so RLS is enforced."""

from datetime import datetime
from typing import Any
from uuid import UUID

import httpx

from documind.api.errors import AppError, UpstreamError
from documind.domain.workspace import Role, Workspace
from documind.settings import Settings


class SupabaseRestClient:
    def __init__(self, settings: Settings, access_token: str) -> None:
        self._base_url = str(settings.supabase_url).rstrip("/") + "/rest/v1"
        self._headers = {
            "apikey": settings.supabase_publishable_key,
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        prefer: str | None = None,
    ) -> Any:
        url = f"{self._base_url}/{path.lstrip('/')}"
        headers = dict(self._headers)
        if prefer is not None:
            headers["Prefer"] = prefer
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.request(
                    method,
                    url,
                    params=params,
                    json=json,
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise UpstreamError() from exc

        if response.status_code == 401:
            raise AppError(401, "unauthorized", "Authentication required")
        if response.status_code == 403:
            raise AppError(403, "forbidden", "Access denied")
        if response.status_code >= 400:
            raise UpstreamError("Data service rejected the request")
        if response.status_code == 204 or not response.content:
            return None
        return response.json()


class SupabaseWorkspaceRepository:
    def __init__(self, client: SupabaseRestClient) -> None:
        self._client = client

    async def list_for_current_user(self) -> list[Workspace]:
        rows = await self._client.request(
            "GET",
            "/workspaces",
            params={
                "select": "id,name,created_by,created_at",
                "order": "created_at.desc",
            },
        )
        if not isinstance(rows, list):
            raise UpstreamError("Unexpected response from data service")
        return [self._to_workspace(row) for row in rows]

    async def create_for_current_user(self, name: str) -> Workspace:
        created_id = await self._client.request(
            "POST",
            "/rpc/create_workspace",
            json={"workspace_name": name},
        )
        workspace_id = self._parse_id(created_id)
        rows = await self._client.request(
            "GET",
            "/workspaces",
            params={
                "select": "id,name,created_by,created_at",
                "id": f"eq.{workspace_id}",
            },
        )
        if not isinstance(rows, list) or not rows:
            raise UpstreamError("Workspace was created but could not be read")
        return self._to_workspace(rows[0])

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

    async def begin_deletion(self, workspace_id: UUID) -> dict[str, Any]:
        result = await self._client.request(
            "POST",
            "/rpc/begin_workspace_deletion",
            json={"p_workspace_id": str(workspace_id)},
        )
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected workspace deletion response")
        return result

    async def delete_workspace(self, workspace_id: UUID) -> None:
        await self._client.request(
            "DELETE",
            "/workspaces",
            params={"id": f"eq.{workspace_id}"},
            prefer="return=minimal",
        )

    @staticmethod
    def _parse_id(value: Any) -> UUID:
        if isinstance(value, str):
            try:
                return UUID(value)
            except ValueError as exc:
                raise UpstreamError("Unexpected workspace identifier") from exc
        raise UpstreamError("Unexpected workspace identifier")

    @staticmethod
    def _to_workspace(row: dict[str, Any]) -> Workspace:
        created_at = row.get("created_at")
        return Workspace(
            id=UUID(str(row["id"])),
            name=str(row["name"]),
            created_by=UUID(str(row["created_by"])),
            created_at=(
                datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
                if created_at is not None
                else datetime.min
            ),
        )
