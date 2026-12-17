"""Workspace deletion integration tests: owner cleanup, cascade, permissions."""

import asyncio
import tempfile
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest

from documind.infrastructure.embeddings import FakeEmbeddingProvider
from documind.infrastructure.storage import StorageError, worker_storage_client
from documind.main import create_app
from documind.settings import Settings
from documind.workers.ingestion import process_ingestion_job
from tests.conftest import REPO_ROOT, AuthUser, LocalSupabase, rest_headers

FIXTURES = REPO_ROOT / "fixtures" / "synthetic"


async def _create_workspace(client: httpx.AsyncClient, user: AuthUser, name: str) -> str:
    response = await client.post(
        "/api/v1/workspaces",
        headers={"Authorization": f"Bearer {user.access_token}"},
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


@pytest.mark.asyncio
async def test_owner_deletes_workspace_and_cleans_all_data_and_storage(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user: AuthUser = user_factory()
    settings = Settings(embedding_provider="fake")
    db_url = settings.dispatcher_database_url.get_secret_value()
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    pdf_bytes = (FIXTURES / "leave_policy_en.pdf").read_bytes()

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        workspace_id = await _create_workspace(client, user, "Delete Me")
        uploaded = await client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers={"Authorization": f"Bearer {user.access_token}"},
            files={"file": ("leave_policy_en.pdf", pdf_bytes, "application/pdf")},
        )
        assert uploaded.status_code == 202, uploaded.text
        document_id = str(uploaded.json()["document"]["id"])
        job_id = str(uploaded.json()["job_id"])

        conversation = await client.post(
            f"/api/v1/workspaces/{workspace_id}/conversations",
            headers={"Authorization": f"Bearer {user.access_token}"},
            json={"title": "Temporary chat"},
        )
        assert conversation.status_code == 201, conversation.text

        with psycopg.connect(db_url, autocommit=True) as conn:
            row = conn.execute(
                "select storage_key from public.documents where id = %s",
                (document_id,),
            ).fetchone()
            assert row is not None
            storage_key = str(row[0])

        deleted = await client.delete(
            f"/api/v1/workspaces/{workspace_id}",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
        assert deleted.status_code == 204, deleted.text

        listed = await client.get(
            "/api/v1/workspaces",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
        assert listed.status_code == 200
        assert all(item["id"] != workspace_id for item in listed.json())

        after_docs = await client.get(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
        assert after_docs.status_code == 404

    with psycopg.connect(db_url, autocommit=True) as conn:
        workspace_count = conn.execute(
            "select count(*) from public.workspaces where id = %s",
            (workspace_id,),
        ).fetchone()
        assert workspace_count is not None and workspace_count[0] == 0
        outbox_count = conn.execute(
            "select count(*) from private.outbox_events where job_id = %s",
            (job_id,),
        ).fetchone()
        assert outbox_count is not None and outbox_count[0] == 0
        for table in [
            "public.workspace_members",
            "public.documents",
            "public.document_versions",
            "public.document_chunks",
            "public.conversations",
            "public.messages",
            "public.message_sources",
            "public.feedback",
            "private.ingestion_jobs",
        ]:
            count_row = conn.execute(
                f"select count(*) from {table} where workspace_id = %s",  # noqa: S608
                (workspace_id,),
            ).fetchone()
            assert count_row is not None and count_row[0] == 0, table

    storage = worker_storage_client(settings)
    with tempfile.TemporaryDirectory() as directory:
        destination = Path(directory) / "missing.pdf"
        with pytest.raises(StorageError) as exc:
            storage.download_to_file(storage_key, destination, settings.max_upload_bytes)
        assert exc.value.code == "storage_object_missing"

    result = await asyncio.to_thread(
        process_ingestion_job,
        job_id,
        settings=settings,
        embedding_provider=FakeEmbeddingProvider(384),
        lease_owner="deleted-workspace-worker",
    )
    assert result == "not_found"


@pytest.mark.asyncio
async def test_non_owner_cannot_delete_workspace(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    owner: AuthUser = user_factory()
    member: AuthUser = user_factory()
    outsider: AuthUser = user_factory()
    app = create_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        workspace_id = await _create_workspace(client, owner, "Protected Workspace")

        outsider_delete = await client.delete(
            f"/api/v1/workspaces/{workspace_id}",
            headers={"Authorization": f"Bearer {outsider.access_token}"},
        )
        assert outsider_delete.status_code == 404
        assert outsider_delete.json()["code"] == "not_found"

        async with httpx.AsyncClient(timeout=10.0) as rest_client:
            added = await rest_client.post(
                f"{local_supabase.api_url}/rest/v1/workspace_members",
                headers={
                    **rest_headers(local_supabase, owner),
                    "Prefer": "return=representation",
                },
                json={
                    "workspace_id": workspace_id,
                    "user_id": member.id,
                    "role": "member",
                },
            )
        assert added.status_code == 201, added.text

        member_delete = await client.delete(
            f"/api/v1/workspaces/{workspace_id}",
            headers={"Authorization": f"Bearer {member.access_token}"},
        )
        assert member_delete.status_code == 403
        assert member_delete.json()["code"] == "forbidden"

        still_there = await client.get(
            "/api/v1/workspaces",
            headers={"Authorization": f"Bearer {owner.access_token}"},
        )
        assert any(item["id"] == workspace_id for item in still_there.json())
