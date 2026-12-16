#!/usr/bin/env python3
"""Real local RAG smoke: real embeddings + real Ollama answer + abstention."""

import asyncio
import json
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
    for raw in (ROOT / ".env").read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def _sse_final(text: str) -> dict[str, object]:
    for block in text.strip().split("\n\n"):
        event = ""
        data = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if event == "final" and data:
            return json.loads(data)
    raise SystemExit("no final SSE event received")


def create_user(api_url: str, anon: str, service: str) -> tuple[str, str]:
    email = f"rag-smoke-{uuid.uuid4().hex[:8]}@example.com"
    password = "rag-smoke-password-123"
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
        return user_id, signed_in.json()["access_token"]


async def flow(token: str, settings: object) -> None:
    from documind.main import create_app
    from documind.workers.dispatcher import dispatch_once

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(transport=transport, base_url="http://rag-smoke", timeout=180) as client:
        workspace = await client.post(
            "/api/v1/workspaces", headers=headers, json={"name": "RAG Smoke"}
        )
        workspace.raise_for_status()
        workspace_id = workspace.json()["id"]
        uploaded = await client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=headers,
            files={"file": (FIXTURE.name, FIXTURE.read_bytes(), "application/pdf")},
        )
        assert uploaded.status_code == 202, uploaded.text
        document_id = uploaded.json()["document"]["id"]
        job_id = uploaded.json()["job_id"]
        await asyncio.to_thread(dispatch_once, settings)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            detail = await client.get(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
                headers=headers,
            )
            status = detail.json()["document"]["status"]
            if status == "ready":
                break
            if status == "failed":
                raise SystemExit(
                    "ingestion failed: " + str(detail.json()["document"].get("safe_error_code"))
                )
            await asyncio.sleep(1)
        else:
            raise SystemExit("timed out waiting for document ready")
        print(f"ingested document ready job={job_id}")

        conversation = await client.post(
            f"/api/v1/workspaces/{workspace_id}/conversations",
            headers=headers,
            json={"title": "Real RAG check"},
        )
        conversation.raise_for_status()
        conversation_id = conversation.json()["id"]

        answer_response = await client.post(
            f"/api/v1/workspaces/{workspace_id}/conversations/{conversation_id}/messages",
            headers=headers,
            json={"question": "How many annual leave days do employees receive?"},
        )
        assert answer_response.status_code == 200, answer_response.text
        final = _sse_final(answer_response.text)
        print("ANSWER:", final["answer"])
        print("GROUNDED:", final["grounded"])
        citations = final["citations"]
        assert isinstance(citations, list)
        for citation in citations:
            print(
                "CITATION:",
                citation["label"],
                citation["document_title"],
                "page",
                citation["page_start"],
                "excerpt=",
                str(citation["excerpt"])[:80].replace("\n", " "),
            )
        if not final["grounded"] or not citations:
            raise SystemExit("expected a grounded answer with citations")
        if not any(c["page_start"] == 1 for c in citations):
            raise SystemExit("expected page 1 citation for leave policy")

        unanswerable = await client.post(
            f"/api/v1/workspaces/{workspace_id}/conversations/{conversation_id}/messages",
            headers=headers,
            json={"question": "What is the capital of France?"},
        )
        assert unanswerable.status_code == 200
        abstain = _sse_final(unanswerable.text)
        print("ABSTENTION:", abstain["answer"], "grounded=", abstain["grounded"])
        if abstain["grounded"] or abstain["citations"]:
            raise SystemExit("expected abstention without citations")

        await client.delete(
            f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
            headers=headers,
        )
        print("cleanup document: ok")


def main() -> None:
    load_env()
    from documind.settings import Settings

    settings = Settings()
    api_url = str(settings.supabase_url).rstrip("/")
    anon = settings.supabase_publishable_key
    service = settings.supabase_service_role_key.get_secret_value()
    try:
        redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2).ping()
    except redis.RedisError as exc:
        raise SystemExit("Redis is not reachable; run `make up`") from exc
    try:
        tags = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=5.0).json()
    except httpx.HTTPError as exc:
        raise SystemExit("Ollama is not reachable; run `ollama serve`") from exc
    names = {model.get("name") for model in tags.get("models", [])}
    if settings.ollama_model not in names:
        raise SystemExit(
            f"Ollama model {settings.ollama_model} missing; run `ollama pull {settings.ollama_model}`"
        )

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
    user_id, token = create_user(api_url, anon, service)
    try:
        time.sleep(3)
        print(
            f"real providers: embeddings={settings.embedding_provider}/{settings.embedding_model} "
            f"llm={settings.llm_provider}/{settings.ollama_model} "
            f"min_similarity={settings.retrieval_min_similarity}"
        )
        asyncio.run(flow(token, settings))
        print("rag smoke OK")
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()
        with httpx.Client(timeout=15.0) as client:
            client.delete(
                f"{api_url}/auth/v1/admin/users/{user_id}",
                headers={"apikey": service, "Authorization": f"Bearer {service}"},
            )


if __name__ == "__main__":
    main()
