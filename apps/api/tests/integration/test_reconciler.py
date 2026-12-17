"""Reconciler integration tests against real local Postgres."""

import asyncio
from typing import Any

import httpx
import psycopg
import pytest

from documind.main import create_app
from documind.settings import Settings
from documind.workers.reconciler import reconcile_once
from tests.conftest import REPO_ROOT, AuthUser, LocalSupabase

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
async def test_reconciler_requeues_expired_job_and_outbox_lease(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    del local_supabase
    user: AuthUser = user_factory()
    settings = Settings(embedding_provider="fake", reconcile_batch_size=10)
    db_url = settings.dispatcher_database_url.get_secret_value()
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    pdf_bytes = (FIXTURES / "leave_policy_en.pdf").read_bytes()

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        workspace_id = await _create_workspace(client, user, "Reconcile Tenant")
        uploaded = await client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers={"Authorization": f"Bearer {user.access_token}"},
            files={"file": ("leave_policy_en.pdf", pdf_bytes, "application/pdf")},
        )
        assert uploaded.status_code == 202, uploaded.text
        document_id = str(uploaded.json()["document"]["id"])
        job_id = str(uploaded.json()["job_id"])

        try:
            with psycopg.connect(db_url, autocommit=True) as conn:
                claimed = conn.execute(
                    "select private.claim_ingestion_job(%s, %s, %s)",
                    (job_id, "reconciler-owner", 1),
                ).fetchone()
                assert claimed is not None and claimed[0]["status"] == "claimed"
                conn.execute(
                    """
                    update private.outbox_events
                    set publish_status = 'pending',
                        lease_expires_at = now() - interval '1 minute',
                        attempts = 1
                    where job_id = %s
                    """,
                    (job_id,),
                )

            await asyncio.sleep(1.5)
            counts = await asyncio.to_thread(reconcile_once, settings)
            assert counts["jobs_retried"] >= 1
            assert counts["outbox_requeued"] >= 1

            with psycopg.connect(db_url, autocommit=True) as conn:
                state = conn.execute(
                    "select state, attempts from private.ingestion_jobs where id = %s",
                    (job_id,),
                ).fetchone()
                doc_status = conn.execute(
                    "select status from public.documents where id = %s",
                    (document_id,),
                ).fetchone()
                outbox_lease = conn.execute(
                    """
                    select lease_expires_at
                    from private.outbox_events
                    where job_id = %s
                    order by created_at desc
                    limit 1
                    """,
                    (job_id,),
                ).fetchone()
                reclaimed = conn.execute(
                    "select private.claim_ingestion_job(%s, %s, %s)",
                    (job_id, "reconciler-owner-2", 60),
                ).fetchone()
            assert state is not None and state[0] == "pending"
            assert state[1] == 1
            assert doc_status is not None and doc_status[0] == "queued"
            assert outbox_lease is not None and outbox_lease[0] is None
            assert reclaimed is not None and reclaimed[0]["status"] == "claimed"
            assert reclaimed[0]["attempts"] == 2

        finally:
            await client.delete(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
                headers={"Authorization": f"Bearer {user.access_token}"},
            )


@pytest.mark.asyncio
async def test_rate_limit_returns_429_after_configured_limit(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    del local_supabase
    from documind.api.deps import get_settings as deps_get_settings
    from documind.api.rate_limit import reset_rate_limiter

    user: AuthUser = user_factory()
    limited = Settings(
        rate_limit_enabled=True,
        rate_limit_backend="memory",
        rate_limit_requests=2,
        rate_limit_window_seconds=60,
    )
    app = create_app()
    app.dependency_overrides[deps_get_settings] = lambda: limited
    reset_rate_limiter()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = {"Authorization": f"Bearer {user.access_token}"}
        first = await client.post("/api/v1/workspaces", headers=headers, json={"name": "Rate 1"})
        second = await client.post("/api/v1/workspaces", headers=headers, json={"name": "Rate 2"})
        third = await client.post("/api/v1/workspaces", headers=headers, json={"name": "Rate 3"})
    assert first.status_code == 201
    assert second.status_code == 201
    assert third.status_code == 429
    assert third.json()["code"] == "rate_limited"
    reset_rate_limiter()
