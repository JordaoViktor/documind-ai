"""Real ingestion integration tests: upload, outbox, worker, retry and deletion."""

from typing import Any

import httpx
import psycopg
import pytest
import redis

from documind.infrastructure.embeddings import FakeEmbeddingProvider
from documind.infrastructure.storage import worker_storage_client
from documind.main import create_app
from documind.settings import Settings
from documind.workers.dispatcher import dispatch_once
from documind.workers.ingestion import process_ingestion_job
from tests.conftest import REPO_ROOT, AuthUser, LocalSupabase, rest_headers

FIXTURES = REPO_ROOT / "fixtures" / "synthetic"


def _worker_settings() -> Settings:
    return Settings(embedding_provider="fake")


def _require_redis(settings: Settings) -> redis.Redis:
    client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
    try:
        client.ping()
    except redis.RedisError as exc:
        raise RuntimeError(
            "Redis is not reachable. Run `make up` before integration tests."
        ) from exc
    return client


async def _create_workspace(client: httpx.AsyncClient, user: AuthUser, name: str) -> str:
    response = await client.post(
        "/api/v1/workspaces",
        headers={"Authorization": f"Bearer {user.access_token}"},
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _upload(
    client: httpx.AsyncClient,
    user: AuthUser,
    workspace_id: str,
    filename: str,
    content: bytes,
    content_type: str,
) -> dict[str, Any]:
    response = await client.post(
        f"/api/v1/workspaces/{workspace_id}/documents",
        headers={"Authorization": f"Bearer {user.access_token}"},
        files={"file": (filename, content, content_type)},
    )
    assert response.status_code == 202, response.text
    body: dict[str, Any] = response.json()
    return body


async def _delete_document(
    client: httpx.AsyncClient,
    user: AuthUser,
    workspace_id: str,
    document_id: str,
) -> None:
    response = await client.delete(
        f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
        headers={"Authorization": f"Bearer {user.access_token}"},
    )
    assert response.status_code in {204, 404}


@pytest.mark.asyncio
async def test_upload_dispatches_and_reaches_ready_with_page_citations(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user: AuthUser = user_factory()
    settings = _worker_settings()
    _require_redis(settings)
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    pdf_bytes = (FIXTURES / "leave_policy_en.pdf").read_bytes()

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        workspace_id = await _create_workspace(client, user, "Ingestion Tenant")
        uploaded = await _upload(
            client,
            user,
            workspace_id,
            "leave_policy_en.pdf",
            pdf_bytes,
            "application/pdf",
        )
        document_id = str(uploaded["document"]["id"])
        job_id = str(uploaded["job_id"])
        assert uploaded["document"]["status"] == "queued"

        try:
            job_before = await client.get(
                f"/api/v1/workspaces/{workspace_id}/jobs/{job_id}",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )
            assert job_before.status_code == 200
            assert job_before.json()["state"] == "pending"
            assert job_before.json()["stage"] == "validating"

            published = dispatch_once(settings)
            assert published >= 1
            with psycopg.connect(
                settings.dispatcher_database_url.get_secret_value(),
                autocommit=True,
            ) as conn:
                row = conn.execute(
                    """
                    select publish_status
                    from private.outbox_events
                    where job_id = %s
                    order by created_at desc
                    limit 1
                    """,
                    (job_id,),
                ).fetchone()
            assert row is not None and row[0] == "published"

            result = process_ingestion_job(
                job_id,
                settings=settings,
                embedding_provider=FakeEmbeddingProvider(384),
                lease_owner="test-worker-1",
            )
            assert result == "completed"

            duplicate = process_ingestion_job(
                job_id,
                settings=settings,
                embedding_provider=FakeEmbeddingProvider(384),
                lease_owner="test-worker-duplicate",
            )
            assert duplicate == "terminal"

            detail = await client.get(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )
            assert detail.status_code == 200
            detail_body = detail.json()
            assert detail_body["document"]["status"] == "ready"
            assert detail_body["document"]["active_version"] == 1
            assert detail_body["latest_job"]["state"] == "succeeded"
            assert detail_body["latest_job"]["attempts"] == 1
            assert detail_body["latest_job"]["progress"]["chunks_indexed"] >= 2

            rest_base = f"{local_supabase.api_url}/rest/v1"
            async with httpx.AsyncClient(timeout=10.0) as rest_client:
                chunks_response = await rest_client.get(
                    f"{rest_base}/document_chunks",
                    params={
                        "document_id": f"eq.{document_id}",
                        "select": "chunk_index,page_start,page_end,token_count,text",
                        "order": "chunk_index.asc",
                    },
                    headers=rest_headers(local_supabase, user),
                )
                versions_response = await rest_client.get(
                    f"{rest_base}/document_versions",
                    params={
                        "document_id": f"eq.{document_id}",
                        "select": "embedding_provider,embedding_model,embedding_dimension",
                    },
                    headers=rest_headers(local_supabase, user),
                )
            assert chunks_response.status_code == 200
            chunks = chunks_response.json()
            assert len(chunks) >= 2
            assert [chunk["chunk_index"] for chunk in chunks] == list(range(len(chunks)))
            pages = {chunk["page_start"] for chunk in chunks}
            assert {1, 2}.issubset(pages)
            assert all(chunk["page_start"] == chunk["page_end"] for chunk in chunks)
            assert all(1 <= chunk["token_count"] <= 250 for chunk in chunks)
            assert versions_response.status_code == 200
            version = versions_response.json()[0]
            assert version["embedding_provider"] == "fake"
            assert version["embedding_dimension"] == 384
        finally:
            await _delete_document(client, user, workspace_id, document_id)

        gone = await client.get(
            f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
        assert gone.status_code == 404


@pytest.mark.asyncio
async def test_failed_job_is_recorded_and_retry_requires_failed_state(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user: AuthUser = user_factory()
    settings = _worker_settings()
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    markdown = (FIXTURES / "remote_work_policy.md").read_bytes()

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        workspace_id = await _create_workspace(client, user, "Failure Tenant")
        uploaded = await _upload(
            client,
            user,
            workspace_id,
            "remote_work_policy.md",
            markdown,
            "text/markdown",
        )
        document_id = str(uploaded["document"]["id"])
        job_id = str(uploaded["job_id"])

        try:
            rest_base = f"{local_supabase.api_url}/rest/v1"
            async with httpx.AsyncClient(timeout=10.0) as rest_client:
                stored = await rest_client.get(
                    f"{rest_base}/documents",
                    params={"id": f"eq.{document_id}", "select": "storage_key"},
                    headers=rest_headers(local_supabase, user),
                )
            storage_key = stored.json()[0]["storage_key"]
            worker_storage_client(settings).delete_object(storage_key)

            result = process_ingestion_job(
                job_id,
                settings=settings,
                embedding_provider=FakeEmbeddingProvider(384),
                lease_owner="test-worker-fail",
            )
            assert result == "failed"

            detail = await client.get(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )
            assert detail.status_code == 200
            body = detail.json()
            assert body["document"]["status"] == "failed"
            assert body["document"]["safe_error_code"] == "storage_object_missing"
            assert body["latest_job"]["state"] == "failed"
            assert body["latest_job"]["safe_error_code"] == "storage_object_missing"

            retried = await client.post(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}/retry",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )
            assert retried.status_code == 202, retried.text
            retried_body = retried.json()
            assert retried_body["document"]["status"] == "queued"
            assert retried_body["job_id"] != job_id

            duplicate_retry = await client.post(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}/retry",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )
            assert duplicate_retry.status_code == 409
            assert duplicate_retry.json()["code"] == "document_not_failed"
        finally:
            await _delete_document(client, user, workspace_id, document_id)


@pytest.mark.asyncio
async def test_retryable_failure_requeues_and_stops_after_max_attempts(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user: AuthUser = user_factory()
    settings = _worker_settings()
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    pdf_bytes = (FIXTURES / "leave_policy_en.pdf").read_bytes()
    db_url = settings.worker_database_url.get_secret_value()

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        workspace_id = await _create_workspace(client, user, "Retry Tenant")
        uploaded = await _upload(
            client,
            user,
            workspace_id,
            "leave_policy_en.pdf",
            pdf_bytes,
            "application/pdf",
        )
        document_id = str(uploaded["document"]["id"])
        job_id = str(uploaded["job_id"])

        try:
            with psycopg.connect(db_url, autocommit=True) as conn:
                first = conn.execute(
                    "select private.claim_ingestion_job(%s, %s, %s)",
                    (job_id, "owner-1", 120),
                ).fetchone()
                assert first is not None and first[0]["status"] == "claimed"
                duplicate = conn.execute(
                    "select private.claim_ingestion_job(%s, %s, %s)",
                    (job_id, "owner-2", 120),
                ).fetchone()
                assert duplicate is not None and duplicate[0]["status"] == "leased"

                first_fail = conn.execute(
                    "select private.fail_ingestion_job(%s, %s, %s, %s, %s)",
                    (job_id, "owner-1", "embedding_failed", True, 0),
                ).fetchone()
                assert first_fail is not None and first_fail[0] == "retry"

                second = conn.execute(
                    "select private.claim_ingestion_job(%s, %s, %s)",
                    (job_id, "owner-2", 120),
                ).fetchone()
                assert second is not None and second[0]["status"] == "claimed"
                assert second[0]["attempts"] == 2

                second_fail = conn.execute(
                    "select private.fail_ingestion_job(%s, %s, %s, %s, %s)",
                    (job_id, "owner-2", "embedding_failed", True, 0),
                ).fetchone()
                assert second_fail is not None and second_fail[0] == "retry"

                third = conn.execute(
                    "select private.claim_ingestion_job(%s, %s, %s)",
                    (job_id, "owner-3", 120),
                ).fetchone()
                assert third is not None and third[0]["status"] == "claimed"
                assert third[0]["attempts"] == 3

                third_fail = conn.execute(
                    "select private.fail_ingestion_job(%s, %s, %s, %s, %s)",
                    (job_id, "owner-3", "embedding_failed", True, 0),
                ).fetchone()
                assert third_fail is not None and third_fail[0] == "failed"

            detail = await client.get(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )
            assert detail.status_code == 200
            body = detail.json()
            assert body["document"]["status"] == "failed"
            assert body["latest_job"]["state"] == "failed"
            assert body["latest_job"]["attempts"] == 3
        finally:
            await _delete_document(client, user, workspace_id, document_id)


@pytest.mark.asyncio
async def test_delete_while_processing_cancels_worker_activation(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user: AuthUser = user_factory()
    settings = _worker_settings()
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    pdf_bytes = (FIXTURES / "leave_policy_en.pdf").read_bytes()
    db_url = settings.worker_database_url.get_secret_value()

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        workspace_id = await _create_workspace(client, user, "Deletion Tenant")
        uploaded = await _upload(
            client,
            user,
            workspace_id,
            "leave_policy_en.pdf",
            pdf_bytes,
            "application/pdf",
        )
        document_id = str(uploaded["document"]["id"])
        job_id = str(uploaded["job_id"])

        with psycopg.connect(db_url, autocommit=True) as conn:
            claimed = conn.execute(
                "select private.claim_ingestion_job(%s, %s, %s)",
                (job_id, "owner-delete-race", 120),
            ).fetchone()
            assert claimed is not None and claimed[0]["status"] == "claimed"

            deleted = await client.delete(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )
            assert deleted.status_code == 204

            chunks_count = conn.execute(
                "select count(*) from public.document_chunks where document_id = %s",
                (document_id,),
            ).fetchone()
            assert chunks_count is not None and chunks_count[0] == 0

            result = process_ingestion_job(
                job_id,
                settings=settings,
                embedding_provider=FakeEmbeddingProvider(384),
                lease_owner="owner-delete-race-2",
            )
            assert result in {"not_found", "terminal", "deleting"}

        gone = await client.get(
            f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
        assert gone.status_code == 404
        job_gone = await client.get(
            f"/api/v1/workspaces/{workspace_id}/jobs/{job_id}",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
        assert job_gone.status_code == 404


@pytest.mark.asyncio
async def test_upload_validation_rejects_unsupported_and_invalid_files(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user: AuthUser = user_factory()
    app = create_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        workspace_id = await _create_workspace(client, user, "Validation Tenant")
        headers = {"Authorization": f"Bearer {user.access_token}"}
        bad_ext = await client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=headers,
            files={"file": ("archive.zip", b"PK\x03\x04", "application/zip")},
        )
        assert bad_ext.status_code == 415
        assert bad_ext.json()["code"] == "unsupported_file_type"

        fake_pdf = await client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=headers,
            files={"file": ("fake.pdf", b"not a pdf", "application/pdf")},
        )
        assert fake_pdf.status_code == 415

        blank = await client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=headers,
            files={"file": ("blank.pdf", pdf_bytes_blank(), "application/pdf")},
        )
        assert blank.status_code == 422
        assert blank.json()["code"] == "scan_only_pdf"

        too_large = await client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=headers,
            files={"file": ("big.txt", b"a" * (20 * 1024 * 1024 + 1), "text/plain")},
        )
        assert too_large.status_code == 413
        assert too_large.json()["code"] == "file_too_large"


def pdf_bytes_blank() -> bytes:
    from io import BytesIO

    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()
