#!/usr/bin/env python3
"""RAG evaluation harness. Uses configured local providers (fake or real) and local Supabase."""

import asyncio
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "fixtures" / "eval" / "dataset.json"
SYNTHETIC = ROOT / "fixtures" / "synthetic"


def load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def parse_sse_final(text: str) -> dict[str, Any]:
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
    raise RuntimeError("no final SSE event")


async def evaluate_user(settings: Any, token: str, user_id: str) -> dict[str, Any]:
    from documind.evaluation.metrics import average, percentile, recall_at_k, reciprocal_rank
    from documind.infrastructure.embeddings import create_embedding_provider
    from documind.main import create_app
    from documind.workers.ingestion import process_ingestion_job

    del user_id
    dataset = json.loads(DATASET.read_text())
    provider = create_embedding_provider(settings)
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {token}"}
    api_url = str(settings.supabase_url).rstrip("/")
    rest_base = f"{api_url}/rest/v1"

    async with httpx.AsyncClient(
        transport=transport, base_url="http://eval", timeout=300
    ) as client:
        workspace = await client.post(
            "/api/v1/workspaces", headers=headers, json={"name": "Eval Workspace"}
        )
        workspace.raise_for_status()
        workspace_id = workspace.json()["id"]
        document_ids: dict[str, str] = {}
        uploads: list[dict[str, Any]] = []
        for entry in dataset["documents"]:
            content = (SYNTHETIC / entry["filename"]).read_bytes()
            uploaded = await client.post(
                f"/api/v1/workspaces/{workspace_id}/documents",
                headers=headers,
                files={"file": (entry["filename"], content, entry["mime"])},
            )
            uploaded.raise_for_status()
            body = uploaded.json()
            document_ids[entry["title"]] = body["document"]["id"]
            uploads.append(body)
        for uploaded in uploads:
            result = await asyncio.to_thread(
                process_ingestion_job,
                uploaded["job_id"],
                settings=settings,
                embedding_provider=provider,
                lease_owner=f"eval-{uuid.uuid4().hex[:6]}",
            )
            if result != "completed":
                raise RuntimeError(f"evaluation ingestion failed: {result}")

        conversation = await client.post(
            f"/api/v1/workspaces/{workspace_id}/conversations",
            headers=headers,
            json={"title": "Eval"},
        )
        conversation.raise_for_status()
        conversation_id = conversation.json()["id"]

        recalls: list[float] = []
        reciprocal_ranks: list[float] = []
        latencies: list[int] = []
        citation_valid: list[bool] = []
        answerable_answered: list[bool] = []
        abstentions_correct: list[bool] = []
        keyword_matches: list[bool] = []
        per_case: list[dict[str, Any]] = []

        for case in dataset["cases"]:
            scoped_ids = None
            if case.get("document_scope"):
                scoped_document_id = document_ids.get(case["document_scope"])
                if scoped_document_id is None:
                    raise RuntimeError(f"scope document missing: {case['document_scope']}")
                scoped_ids = [scoped_document_id]
            vector = provider.embed_query(case["question"])
            vector_text = json.dumps(vector, separators=(",", ":"))
            retrieved = httpx.post(
                f"{rest_base}/rpc/match_document_chunks",
                headers={
                    "apikey": settings.supabase_publishable_key,
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                json={
                    "p_workspace_id": workspace_id,
                    "p_query_embedding": vector_text,
                    "p_document_ids": scoped_ids,
                    "p_top_k": settings.retrieval_top_k,
                    "p_min_similarity": settings.retrieval_min_similarity,
                },
                timeout=30,
            )
            retrieved.raise_for_status()
            rows = retrieved.json()
            flags = [
                row["document_title"] == case.get("expected_document")
                and (
                    case.get("expected_page") is None
                    or row["page_start"] == case.get("expected_page")
                )
                for row in rows
            ]
            recall = recall_at_k(flags) if case["answerable"] else None
            mrr = reciprocal_rank(flags) if case["answerable"] else None
            if case["answerable"]:
                recalls.append(recall or 0.0)
                reciprocal_ranks.append(mrr or 0.0)

            started = time.perf_counter()
            response = await client.post(
                f"/api/v1/workspaces/{workspace_id}/conversations/{conversation_id}/messages",
                headers=headers,
                json={
                    "question": case["question"],
                    "document_ids": scoped_ids,
                },
            )
            response.raise_for_status()
            latency_ms = int((time.perf_counter() - started) * 1000)
            latencies.append(latency_ms)
            final = parse_sse_final(response.text)
            grounded = bool(final["grounded"])
            citations = final["citations"]
            structural_valid = (
                grounded
                and len(citations) > 0
                and all(
                    isinstance(c["label"], str) and c["label"].startswith("S")
                    for c in citations
                )
            )
            if case["answerable"]:
                citation_valid.append(structural_valid)
                answerable_answered.append(structural_valid)
                keyword_ok = any(
                    keyword.lower() in str(final["answer"]).lower()
                    for keyword in case.get("expected_keywords", [])
                )
                keyword_matches.append(keyword_ok)
            else:
                abstentions_correct.append(not grounded and len(citations) == 0)
            per_case.append(
                {
                    "id": case["id"],
                    "answerable": case["answerable"],
                    "recall_at_k": recall,
                    "mrr": mrr,
                    "grounded": grounded,
                    "citations": [c["label"] for c in citations],
                    "answer": str(final["answer"])[:200],
                    "latency_ms": latency_ms,
                    "retrieval_rank_relevant": flags,
                }
            )

        # Cross-tenant retrieval check with a second user.
        with httpx.Client(timeout=15.0) as admin:
            email = f"eval-other-{uuid.uuid4().hex[:8]}@example.com"
            password = "eval-password-123"
            created = admin.post(
                f"{api_url}/auth/v1/admin/users",
                headers={
                    "apikey": settings.supabase_service_role_key.get_secret_value(),
                    "Authorization": f"Bearer {settings.supabase_service_role_key.get_secret_value()}",
                },
                json={"email": email, "password": password, "email_confirm": True},
            )
            created.raise_for_status()
            other_id = created.json()["id"]
            signed_in = admin.post(
                f"{api_url}/auth/v1/token",
                params={"grant_type": "password"},
                headers={"apikey": settings.supabase_publishable_key},
                json={"email": email, "password": password},
            )
            signed_in.raise_for_status()
            other_token = signed_in.json()["access_token"]
            cross = admin.post(
                f"{rest_base}/rpc/match_document_chunks",
                headers={
                    "apikey": settings.supabase_publishable_key,
                    "Authorization": f"Bearer {other_token}",
                    "Content-Type": "application/json",
                },
                json={
                    "p_workspace_id": workspace_id,
                    "p_query_embedding": json.dumps(
                        provider.embed_query("annual leave"), separators=(",", ":")
                    ),
                    "p_top_k": 8,
                    "p_min_similarity": 0.0,
                },
            )
            cross_rows = cross.json() if cross.status_code == 200 else []
            admin.delete(
                f"{api_url}/auth/v1/admin/users/{other_id}",
                headers={
                    "apikey": settings.supabase_service_role_key.get_secret_value(),
                    "Authorization": f"Bearer {settings.supabase_service_role_key.get_secret_value()}",
                },
            )

        for document_id in document_ids.values():
            await client.delete(
                f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
                headers=headers,
            )
        httpx.delete(
            f"{rest_base}/workspaces",
            params={"id": f"eq.{workspace_id}"},
            headers={
                "apikey": settings.supabase_publishable_key,
                "Authorization": f"Bearer {token}",
            },
            timeout=15,
        )

    return {
        "dataset_version": dataset["version"],
        "embedding_provider": provider.metadata.provider,
        "embedding_model": provider.metadata.model,
        "embedding_dimension": provider.metadata.dimension,
        "llm_provider": settings.llm_provider,
        "llm_model": settings.ollama_model if settings.llm_provider == "ollama" else "fake-llm",
        "retrieval_min_similarity": settings.retrieval_min_similarity,
        "retrieval_top_k": settings.retrieval_top_k,
        "sample_size": len(dataset["cases"]),
        "retrieval_recall_at_k": round(average(recalls), 4),
        "retrieval_mrr": round(average(reciprocal_ranks), 4),
        "citation_validity_rate": round(
            average([1.0 if flag else 0.0 for flag in citation_valid]), 4
        ),
        "answerable_answered_rate": round(
            average([1.0 if flag else 0.0 for flag in answerable_answered]), 4
        ),
        "keyword_match_rate": round(
            average([1.0 if flag else 0.0 for flag in keyword_matches]), 4
        ),
        "abstention_accuracy_unanswerable": round(
            average([1.0 if flag else 0.0 for flag in abstentions_correct]), 4
        ),
        "cross_tenant_results": len(cross_rows),
        "latency_ms_p50": round(percentile(latencies, 0.5), 1),
        "latency_ms_p95": round(percentile(latencies, 0.95), 1),
        "cases": per_case,
    }


def main() -> None:
    load_env()
    from documind.settings import Settings

    settings = Settings()
    api_url = str(settings.supabase_url).rstrip("/")
    anon = settings.supabase_publishable_key
    service = settings.supabase_service_role_key.get_secret_value()
    email = f"eval-{uuid.uuid4().hex[:8]}@example.com"
    password = "eval-password-123"
    admin_headers = {"apikey": service, "Authorization": f"Bearer {service}"}
    with httpx.Client(timeout=15.0) as client:
        created = client.post(
            f"{api_url}/auth/v1/admin/users",
            headers=admin_headers,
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
    try:
        report = asyncio.run(evaluate_user(settings, token, user_id))
        print(json.dumps(report, indent=2, ensure_ascii=False))
    finally:
        with httpx.Client(timeout=15.0) as client:
            client.delete(
                f"{api_url}/auth/v1/admin/users/{user_id}",
                headers=admin_headers,
            )


if __name__ == "__main__":
    main()
