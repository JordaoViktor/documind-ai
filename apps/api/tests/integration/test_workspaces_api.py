"""API workspace flow against real local Supabase and RLS."""

from typing import Any

import httpx

from documind.main import create_app
from tests.conftest import AuthUser, LocalSupabase


async def test_workspace_api_create_list_and_isolation(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user_a: AuthUser = user_factory()
    user_b: AuthUser = user_factory()
    app = create_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/v1/workspaces",
            headers={"Authorization": f"Bearer {user_a.access_token}"},
            json={"name": "  Alpha Workspace  "},
        )
    assert created.status_code == 201, created.text
    workspace = created.json()
    assert workspace["name"] == "Alpha Workspace"
    workspace_id = workspace["id"]

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        list_a = await client.get(
            "/api/v1/workspaces",
            headers={"Authorization": f"Bearer {user_a.access_token}"},
        )
        list_b = await client.get(
            "/api/v1/workspaces",
            headers={"Authorization": f"Bearer {user_b.access_token}"},
        )
        invalid = await client.post(
            "/api/v1/workspaces",
            headers={"Authorization": f"Bearer {user_a.access_token}"},
            json={"name": "   "},
        )

    assert list_a.status_code == 200
    assert any(row["id"] == workspace_id for row in list_a.json())
    assert list_b.status_code == 200
    assert all(row["id"] != workspace_id for row in list_b.json())
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "validation_error"


async def test_workspace_endpoint_rejects_missing_token() -> None:
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/workspaces", json={"name": "No auth"})
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"
