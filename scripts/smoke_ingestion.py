#!/usr/bin/env python3
"""End-to-end ingestion smoke: upload -> outbox -> Redis -> real Celery worker -> ready."""

import asyncio
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import redis

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "apps" / "api"
FIXTURE = ROOT / "fixtures" / "synthetic" / "leave_policy_en.pdf"


def load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        raise SystemExit(".env not found; run `make bootstrap` first")
    for raw in env_file.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def create_user(api_url: str, anon: str, service: str) -> tuple[str, str, str]:
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.com"
    password = "smoke-local-password-123"
    admin = {"apikey": service, "Authorization": f"Bearer {service}"}
    with httpx.Client(timeout=15.0) as client:
        created = client.post(
            f"{api_url}/auth/v1/admin/users",
            headers=admin,
            json={"email": email, "password": password, "email_confirm": True},
        )
        created.raise_for_status()
        user_id = created.json()["id"]
        signed_in = client.post(
            f"{api_url}/auth/v1/token",
            params={"grant_type": "password"},
            headers={"apikey": anon},
            json={"email": email, "password": password},
        )
        signed_in.raise_for_status()
        token = signed_in.json()["access_token"]
    return user_id, email, token


async def run_flow(token: str, user_id: str) -> tuple[str, str, str]:
    from documind.settings import Settings
    from documind.workers.dispatcher import dispatch_once

    settings = Settings()
    app = __import__("documind.main", fromlist=["create_app"]).create_app()
    transport = httpx.ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(transport=transport, base_url="http://smoke") as client:
        workspace = await client.post(
            "/api/v1/workspaces",
            headers=headers,
            json={"name": "Smoke Workspace"},
        )
        workspace.raise_for_status()
        workspace_id = workspace.json()["id"]

        uploaded = await client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=headers,
            files={"file": (FIXTURE.name, FIXTURE.read_bytes(), "application/pdf")},
        )
        if uploaded.status_code != 202:
            raise SystemExit(f"upload failed: {uploaded.status_code} {uploaded.text}")
        body = uploaded.json()
        document_id = body["document"]["id"]
        job_id = body["job_id"]
        print(f"upload accepted: document={document_id} job={job_id}")

        published = await asyncio.to_thread(dispatch_once, settings)
        print(f"dispatcher published events: {published}")

        deadline = time.monotonic() + 45
        last_status = "unknown"
        while time.monotonic() < deadline:
            detail = await client.get(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
                headers=headers,
            )
            detail.raise_for_status()
            payload = detail.json()
            last_status = str(payload["document"]["status"])
            if last_status == "ready":
                print(
                    "document ready: active_version="
                    f"{payload['document']['active_version']} "
                    f"chunks={payload['latest_job']['progress'].get('chunks_indexed')}"
                )
                return workspace_id, document_id, last_status
            if last_status == "failed":
                raise SystemExit(
                    "ingestion failed: " + str(payload["document"].get("safe_error_code"))
                )
            await asyncio.sleep(0.5)
        raise SystemExit(f"timed out waiting for ready; last status={last_status}")


def cleanup(
    api_url: str,
    anon: str,
    service: str,
    token: str,
    user_id: str,
    workspace_id: str,
    document_id: str,
) -> None:
    with httpx.Client(timeout=15.0) as client:
        client.delete(
            f"{api_url}/rest/v1/documents",
            params={"id": f"eq.{document_id}"},
            headers={"apikey": anon, "Authorization": f"Bearer {token}"},
        )
        client.delete(
            f"{api_url}/rest/v1/workspaces",
            params={"id": f"eq.{workspace_id}"},
            headers={"apikey": anon, "Authorization": f"Bearer {token}"},
        )
        client.delete(
            f"{api_url}/auth/v1/admin/users/{user_id}",
            headers={"apikey": service, "Authorization": f"Bearer {service}"},
        )


def main() -> None:
    load_env()
    from documind.settings import Settings

    settings = Settings()
    api_url = str(settings.supabase_url).rstrip("/")
    anon = settings.supabase_publishable_key
    service = settings.supabase_service_role_key.get_secret_value()
    if not anon or not service:
        raise SystemExit("Supabase local keys missing; run `make bootstrap` and fill .env")
    try:
        redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2).ping()
    except redis.RedisError as exc:
        raise SystemExit("Redis is not reachable; run `make up` first") from exc
    health = httpx.get(f"{api_url}/auth/v1/health", timeout=5.0)
    health.raise_for_status()

    worker = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "celery",
            "-A",
            "documind.workers.celery_app",
            "worker",
            "--pool=solo",
            "--concurrency=1",
            "--loglevel=WARNING",
            "-Q",
            "documind",
        ],
        cwd=API_DIR,
        env=os.environ.copy(),
    )
    user_id, _, token = create_user(api_url, anon, service)
    workspace_id = document_id = ""
    try:
        time.sleep(3)
        if worker.poll() is not None:
            raise SystemExit("Celery worker exited during startup")
        print(f"celery worker started pid={worker.pid}")
        workspace_id, document_id, _ = asyncio.run(run_flow(token, user_id))
        print(f"smoke OK provider={settings.embedding_provider}")
    finally:
        if workspace_id and document_id:
            cleanup(api_url, anon, service, token, user_id, workspace_id, document_id)
        worker.terminate()
        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()


if __name__ == "__main__":
    main()
