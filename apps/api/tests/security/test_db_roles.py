"""Least-privilege worker/dispatcher DB role tests."""

from typing import Any

import psycopg
import pytest

from documind.settings import Settings


def test_worker_role_can_call_worker_rpc_but_not_read_tables(
    local_supabase: Any,
) -> None:
    del local_supabase
    settings = Settings()
    db_url = settings.worker_database_url.get_secret_value()
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("set role documind_worker")
        result = conn.execute(
            "select private.claim_ingestion_job(gen_random_uuid(), %s, 30)",
            ("role-test",),
        ).fetchone()
        assert result is not None and result[0]["status"] == "not_found"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("select count(*) from public.documents")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("select count(*) from private.ingestion_jobs")


def test_dispatcher_role_can_claim_outbox_but_not_read_tables(
    local_supabase: Any,
) -> None:
    del local_supabase
    settings = Settings()
    db_url = settings.dispatcher_database_url.get_secret_value()
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("set role documind_dispatcher")
        rows = conn.execute("select * from private.claim_outbox_events(1, 30, 10)").fetchall()
        assert isinstance(rows, list)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("select count(*) from public.documents")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("select count(*) from private.outbox_events")
