"""RAG end-to-end integration: retrieval, SSE, citation validation, abstention, feedback."""

import asyncio
import json
from typing import Any

import httpx
import pytest

from documind.api.deps import get_embedding_provider, get_llm_provider
from documind.infrastructure.embeddings import FakeEmbeddingProvider
from documind.infrastructure.llm import FakeLLMProvider
from documind.main import create_app
from documind.settings import Settings, get_settings
from documind.workers.ingestion import process_ingestion_job
from tests.conftest import REPO_ROOT, AuthUser, LocalSupabase, rest_headers

FIXTURES = REPO_ROOT / "fixtures" / "synthetic"


def _rag_settings() -> Settings:
    return Settings(
        embedding_provider="fake",
        llm_provider="fake",
        retrieval_min_similarity=0.15,
        graph_max_retries=1,
        sse_heartbeat_seconds=5.0,
    )


def _app(settings: Settings) -> Any:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_embedding_provider] = lambda: FakeEmbeddingProvider(384)
    app.dependency_overrides[get_llm_provider] = lambda: FakeLLMProvider()
    return app


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.strip().split("\n\n"):
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


async def _create_workspace(client: httpx.AsyncClient, user: AuthUser, name: str) -> str:
    response = await client.post(
        "/api/v1/workspaces",
        headers={"Authorization": f"Bearer {user.access_token}"},
        json={"name": name},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _upload_and_process(
    client: httpx.AsyncClient,
    user: AuthUser,
    workspace_id: str,
    filename: str,
    content: bytes,
    content_type: str,
    settings: Settings,
) -> str:
    response = await client.post(
        f"/api/v1/workspaces/{workspace_id}/documents",
        headers={"Authorization": f"Bearer {user.access_token}"},
        files={"file": (filename, content, content_type)},
    )
    assert response.status_code == 202, response.text
    body = response.json()
    document_id = str(body["document"]["id"])
    job_id = str(body["job_id"])
    result = await asyncio.to_thread(
        process_ingestion_job,
        job_id,
        settings=settings,
        embedding_provider=FakeEmbeddingProvider(384),
        lease_owner=f"rag-test-{filename}",
    )
    assert result == "completed"
    return document_id


async def _ask(
    client: httpx.AsyncClient,
    user: AuthUser,
    workspace_id: str,
    conversation_id: str,
    payload: dict[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    response = await client.post(
        f"/api/v1/workspaces/{workspace_id}/conversations/{conversation_id}/messages",
        headers={"Authorization": f"Bearer {user.access_token}"},
        json=payload,
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return _parse_sse(response.text)


@pytest.mark.asyncio
async def test_rag_answer_citations_history_feedback_and_abstention(
    local_supabase: LocalSupabase,
    user_factory: Any,
) -> None:
    user: AuthUser = user_factory()
    settings = _rag_settings()
    app = _app(settings)
    transport = httpx.ASGITransport(app=app)
    pdf_bytes = (FIXTURES / "leave_policy_en.pdf").read_bytes()

    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=30) as client:
        workspace_id = await _create_workspace(client, user, "RAG Tenant")
        document_id = await _upload_and_process(
            client,
            user,
            workspace_id,
            "leave_policy_en.pdf",
            pdf_bytes,
            "application/pdf",
            settings,
        )
        created = await client.post(
            f"/api/v1/workspaces/{workspace_id}/conversations",
            headers={"Authorization": f"Bearer {user.access_token}"},
            json={"title": "Leave questions"},
        )
        assert created.status_code == 201, created.text
        conversation_id = str(created.json()["id"])

        events = await _ask(
            client,
            user,
            workspace_id,
            conversation_id,
            {"question": "How many annual leave days do employees receive?"},
        )
        event_names = [name for name, _ in events]
        assert "status" in event_names
        assert "delta" in event_names
        assert "final" in event_names
        stages = [data.get("stage") for name, data in events if name == "status"]
        assert "retrieving" in stages
        assert "generating" in stages
        assert "validating_answer" in stages

        final = next(data for name, data in events if name == "final")
        assert final["grounded"] is True
        assert final["answer"].strip() != ""
        assert "25 days" in final["answer"]
        assert "[S1]" in final["answer"]
        assert final["request_id"]
        assert final["timings"]["total_ms"] >= 0
        citations = final["citations"]
        assert len(citations) >= 1
        first = citations[0]
        assert first["label"] == "S1"
        assert first["document_id"] == document_id
        assert first["page_start"] == 1
        assert first["page_end"] == 1
        assert first["version"] == 1
        assert "25 days" in first["excerpt"]
        message_id = final["message_id"]
        assert message_id

        history = await client.get(
            f"/api/v1/workspaces/{workspace_id}/conversations/{conversation_id}/messages",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
        assert history.status_code == 200
        messages = history.json()
        assert [message["role"] for message in messages] == ["user", "assistant"]
        assert messages[0]["content"] == "How many annual leave days do employees receive?"
        assert messages[1]["id"] == message_id
        assert messages[1]["sources"][0]["citation_label"] == "S1"
        assert messages[1]["sources"][0]["page_start"] == 1

        feedback = await client.post(
            f"/api/v1/workspaces/{workspace_id}/messages/{message_id}/feedback",
            headers={"Authorization": f"Bearer {user.access_token}"},
            json={"rating": 1, "comment": "Useful"},
        )
        assert feedback.status_code == 200, feedback.text
        assert feedback.json()["rating"] == 1
        updated = await client.post(
            f"/api/v1/workspaces/{workspace_id}/messages/{message_id}/feedback",
            headers={"Authorization": f"Bearer {user.access_token}"},
            json={"rating": -1, "comment": None},
        )
        assert updated.status_code == 200
        assert updated.json()["rating"] == -1

        unanswerable_en = await _ask(
            client,
            user,
            workspace_id,
            conversation_id,
            {"question": "What is the capital of France?"},
        )
        en_final = next(data for name, data in unanswerable_en if name == "final")
        assert en_final["grounded"] is False
        assert en_final["citations"] == []
        assert "insufficient evidence" in en_final["answer"].lower()
        assert "generating" not in [
            data.get("stage") for name, data in unanswerable_en if name == "status"
        ]

        unanswerable_pt = await _ask(
            client,
            user,
            workspace_id,
            conversation_id,
            {"question": "Qual é a capital da França?"},
        )
        pt_final = next(data for name, data in unanswerable_pt if name == "final")
        assert pt_final["grounded"] is False
        assert "evidências suficientes" in pt_final["answer"]

        # Scope filter: only the selected document can be cited.
        remote_bytes = (FIXTURES / "remote_work_policy.md").read_bytes()
        remote_doc_id = await _upload_and_process(
            client,
            user,
            workspace_id,
            "remote_work_policy.md",
            remote_bytes,
            "text/markdown",
            settings,
        )
        scoped = await _ask(
            client,
            user,
            workspace_id,
            conversation_id,
            {
                "question": "How many days per week can employees work remotely?",
                "document_ids": [remote_doc_id],
            },
        )
        scoped_final = next(data for name, data in scoped if name == "final")
        assert scoped_final["grounded"] is True
        assert all(
            citation["document_id"] == remote_doc_id for citation in scoped_final["citations"]
        )
        assert any("three days" in citation["excerpt"] for citation in scoped_final["citations"])

        # Hybrid lexical retrieval ranks exact keyword matches even with a weak vector.
        hybrid_vector = FakeEmbeddingProvider(384).embed_query("unrelated-vector-xyz")
        async with httpx.AsyncClient(timeout=10.0) as rest_client:
            hybrid = await rest_client.post(
                f"{local_supabase.api_url}/rest/v1/rpc/match_document_chunks_hybrid",
                headers=rest_headers(local_supabase, user),
                json={
                    "p_workspace_id": workspace_id,
                    "p_query_embedding": json.dumps(hybrid_vector, separators=(",", ":")),
                    "p_query_text": "three days remotely manager approval",
                    "p_top_k": 8,
                    "p_min_similarity": -1.0,
                    "p_lexical_weight": 1.0,
                },
            )
        other: AuthUser = user_factory()
        other_workspace = await _create_workspace(client, other, "Other RAG Tenant")
        denied_history = await client.get(
            f"/api/v1/workspaces/{other_workspace}/conversations/{conversation_id}/messages",
            headers={"Authorization": f"Bearer {other.access_token}"},
        )
        assert denied_history.status_code == 404
        denied_question = await client.post(
            f"/api/v1/workspaces/{other_workspace}/conversations/{conversation_id}/messages",
            headers={"Authorization": f"Bearer {other.access_token}"},
            json={"question": "What is the leave policy?"},
        )
        assert denied_question.status_code == 404
        denied_feedback = await client.post(
            f"/api/v1/workspaces/{other_workspace}/messages/{message_id}/feedback",
            headers={"Authorization": f"Bearer {other.access_token}"},
            json={"rating": 1},
        )
        assert denied_feedback.status_code == 404

        # Direct cross-tenant retrieval RPC returns no chunks.
        vector = FakeEmbeddingProvider(384).embed_query("annual leave days")
        vector_text = json.dumps(vector, separators=(",", ":"))
        async with httpx.AsyncClient(timeout=10.0) as rest_client:
            rest_base = f"{local_supabase.api_url}/rest/v1"
            cross = await rest_client.post(
                f"{rest_base}/rpc/match_document_chunks",
                headers=rest_headers(local_supabase, other),
                json={
                    "p_workspace_id": workspace_id,
                    "p_query_embedding": vector_text,
                    "p_document_ids": [document_id],
                    "p_top_k": 8,
                    "p_min_similarity": 0.0,
                },
            )
            wrong_doc = await rest_client.post(
                f"{rest_base}/rpc/match_document_chunks",
                headers=rest_headers(local_supabase, user),
                json={
                    "p_workspace_id": workspace_id,
                    "p_query_embedding": vector_text,
                    "p_document_ids": [remote_doc_id],
                    "p_top_k": 8,
                    "p_min_similarity": -1.0,
                },
            )
        assert cross.status_code == 200 and cross.json() == []
        assert wrong_doc.status_code == 200
        assert all(row["document_id"] == remote_doc_id for row in wrong_doc.json())
        assert hybrid.status_code == 200, hybrid.text
        hybrid_rows = hybrid.json()
        assert hybrid_rows
        assert hybrid_rows[0]["document_id"] == remote_doc_id
        assert hybrid_rows[0]["lexical_score"] > 0

        await client.delete(
            f"/api/v1/workspaces/{workspace_id}/documents/{document_id}",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
        await client.delete(
            f"/api/v1/workspaces/{workspace_id}/documents/{remote_doc_id}",
            headers={"Authorization": f"Bearer {user.access_token}"},
        )
