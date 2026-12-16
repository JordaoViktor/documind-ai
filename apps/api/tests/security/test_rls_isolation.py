"""Real two-user RLS isolation tests against local Supabase."""

from typing import Any

import httpx
import pytest

from tests.conftest import AuthUser, LocalSupabase, rest_headers


def _rest_url(supabase: LocalSupabase, path: str) -> str:
    return f"{supabase.api_url}/rest/v1/{path.lstrip('/')}"


async def _create_workspace_via_rpc(
    supabase: LocalSupabase,
    user: AuthUser,
    name: str,
) -> str:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            _rest_url(supabase, "rpc/create_workspace"),
            headers=rest_headers(supabase, user),
            json={"workspace_name": name},
        )
    assert response.status_code == 200, response.text
    return str(response.json())


async def _insert_document(
    supabase: LocalSupabase,
    user: AuthUser,
    workspace_id: str,
    title: str,
) -> httpx.Response:
    payload = {
        "workspace_id": workspace_id,
        "uploaded_by": user.id,
        "title": title,
        "storage_key": f"{workspace_id}/00000000-0000-4000-8000-000000000000/doc/original.pdf",
        "mime_type": "application/pdf",
        "size_bytes": 128,
        "sha256": "a" * 64,
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        return await client.post(
            _rest_url(supabase, "documents"),
            headers={**rest_headers(supabase, user), "Prefer": "return=representation"},
            json=payload,
        )


@pytest.mark.asyncio
async def test_two_users_have_isolated_workspaces_and_documents(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user_a: AuthUser = user_factory()
    user_b: AuthUser = user_factory()

    workspace_a = await _create_workspace_via_rpc(local_supabase, user_a, "Tenant Alpha")
    workspace_b = await _create_workspace_via_rpc(local_supabase, user_b, "Tenant Beta")

    async with httpx.AsyncClient(timeout=10.0) as client:
        list_a = await client.get(
            _rest_url(local_supabase, "workspaces"),
            headers=rest_headers(local_supabase, user_a),
        )
        list_b = await client.get(
            _rest_url(local_supabase, "workspaces"),
            headers=rest_headers(local_supabase, user_b),
        )
    assert list_a.status_code == 200
    assert list_b.status_code == 200
    ids_a = {row["id"] for row in list_a.json()}
    ids_b = {row["id"] for row in list_b.json()}
    assert workspace_a in ids_a
    assert workspace_a not in ids_b
    assert workspace_b in ids_b
    assert workspace_b not in ids_a

    created = await _insert_document(local_supabase, user_a, workspace_a, "Alpha secret")
    assert created.status_code == 201, created.text
    document_a = created.json()[0]["id"]
    await _insert_document(local_supabase, user_b, workspace_b, "Beta secret")

    async with httpx.AsyncClient(timeout=10.0) as client:
        b_reads_a_docs = await client.get(
            _rest_url(local_supabase, "documents"),
            params={"workspace_id": f"eq.{workspace_a}", "select": "id,title"},
            headers=rest_headers(local_supabase, user_b),
        )
        b_forges_doc = await _insert_document(local_supabase, user_b, workspace_a, "Forged")
        b_updates_a_doc = await client.patch(
            _rest_url(local_supabase, "documents"),
            params={"id": f"eq.{document_a}"},
            headers={**rest_headers(local_supabase, user_b), "Prefer": "return=representation"},
            json={"title": "Hijacked"},
        )
        b_deletes_a_doc = await client.delete(
            _rest_url(local_supabase, "documents"),
            params={"id": f"eq.{document_a}"},
            headers=rest_headers(local_supabase, user_b),
        )
        a_reads_doc = await client.get(
            _rest_url(local_supabase, "documents"),
            params={"id": f"eq.{document_a}", "select": "id,title"},
            headers=rest_headers(local_supabase, user_a),
        )

    assert b_reads_a_docs.status_code == 200
    assert b_reads_a_docs.json() == []
    assert b_forges_doc.status_code in {401, 403}
    assert b_updates_a_doc.status_code in {200, 204}
    assert b_updates_a_doc.json() in ([], None) or b_updates_a_doc.content in (b"", b"[]")
    assert b_deletes_a_doc.status_code in {200, 204}
    assert a_reads_doc.status_code == 200
    assert a_reads_doc.json()[0]["title"] == "Alpha secret"


@pytest.mark.asyncio
async def test_membership_and_conversation_isolation(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user_a: AuthUser = user_factory()
    user_b: AuthUser = user_factory()
    workspace_a = await _create_workspace_via_rpc(local_supabase, user_a, "Private Space")

    async with httpx.AsyncClient(timeout=10.0) as client:
        b_adds_self = await client.post(
            _rest_url(local_supabase, "workspace_members"),
            headers={**rest_headers(local_supabase, user_b), "Prefer": "return=representation"},
            json={"workspace_id": workspace_a, "user_id": user_b.id, "role": "owner"},
        )
        b_reads_members = await client.get(
            _rest_url(local_supabase, "workspace_members"),
            params={"workspace_id": f"eq.{workspace_a}"},
            headers=rest_headers(local_supabase, user_b),
        )
        a_conversation = await client.post(
            _rest_url(local_supabase, "conversations"),
            headers={**rest_headers(local_supabase, user_a), "Prefer": "return=representation"},
            json={"workspace_id": workspace_a, "user_id": user_a.id, "title": "Private chat"},
        )
        assert a_conversation.status_code == 201, a_conversation.text
        conversation_id = a_conversation.json()[0]["id"]

        b_reads_conversation = await client.get(
            _rest_url(local_supabase, "conversations"),
            params={"id": f"eq.{conversation_id}"},
            headers=rest_headers(local_supabase, user_b),
        )
        b_inserts_message = await client.post(
            _rest_url(local_supabase, "messages"),
            headers={**rest_headers(local_supabase, user_b), "Prefer": "return=representation"},
            json={
                "conversation_id": conversation_id,
                "workspace_id": workspace_a,
                "role": "user",
                "content": "forged",
            },
        )
        b_reads_messages = await client.get(
            _rest_url(local_supabase, "messages"),
            params={"conversation_id": f"eq.{conversation_id}"},
            headers=rest_headers(local_supabase, user_b),
        )

    assert b_adds_self.status_code in {401, 403}
    assert b_reads_members.status_code == 200
    assert b_reads_members.json() == []
    assert b_reads_conversation.status_code == 200
    assert b_reads_conversation.json() == []
    assert b_inserts_message.status_code in {401, 403}
    assert b_reads_messages.status_code == 200
    assert b_reads_messages.json() == []


@pytest.mark.asyncio
async def test_storage_bucket_is_private_and_workspace_scoped(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user_a: AuthUser = user_factory()
    user_b: AuthUser = user_factory()
    workspace_a = await _create_workspace_via_rpc(local_supabase, user_a, "Storage Tenant")
    created = await _insert_document(local_supabase, user_a, workspace_a, "Stored PDF")
    assert created.status_code == 201, created.text
    document_id = created.json()[0]["id"]
    version_id = "11111111-1111-4111-8111-111111111111"
    object_path = f"{workspace_a}/{document_id}/{version_id}/original.pdf"
    upload_url = f"{local_supabase.api_url}/storage/v1/object/documents/{object_path}"

    async with httpx.AsyncClient(timeout=10.0) as client:
        b_upload = await client.post(
            upload_url,
            headers={
                "apikey": local_supabase.anon_key,
                "Authorization": f"Bearer {user_b.access_token}",
                "Content-Type": "application/pdf",
            },
            content=b"%PDF-1.4 synthetic",
        )
        a_upload = await client.post(
            upload_url,
            headers={
                "apikey": local_supabase.anon_key,
                "Authorization": f"Bearer {user_a.access_token}",
                "Content-Type": "application/pdf",
            },
            content=b"%PDF-1.4 synthetic",
        )
        b_download = await client.get(
            upload_url,
            headers={
                "apikey": local_supabase.anon_key,
                "Authorization": f"Bearer {user_b.access_token}",
            },
        )
        a_download = await client.get(
            upload_url,
            headers={
                "apikey": local_supabase.anon_key,
                "Authorization": f"Bearer {user_a.access_token}",
            },
        )
        await client.request(
            "DELETE",
            f"{local_supabase.api_url}/storage/v1/object/documents",
            headers={
                "apikey": local_supabase.anon_key,
                "Authorization": f"Bearer {user_a.access_token}",
                "Content-Type": "application/json",
            },
            json={"prefixes": [object_path]},
        )

    assert b_upload.status_code in {400, 401, 403}
    assert a_upload.status_code == 200, a_upload.text
    assert b_download.status_code in {400, 403, 404}
    assert a_download.status_code == 200
    assert a_download.content == b"%PDF-1.4 synthetic"
