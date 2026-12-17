"""Supabase PostgREST conversation/retrieval repository using caller JWT."""

from datetime import datetime
from typing import Any
from uuid import UUID

from documind.api.errors import UpstreamError
from documind.domain.chat import (
    Conversation,
    FeedbackResult,
    Message,
    MessageRole,
    MessageSource,
)
from documind.infrastructure.supabase.rest import SupabaseRestClient
from documind.rag.prompts import RetrievedChunk


def _dt(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _parse_conversation(row: dict[str, Any]) -> Conversation:
    return Conversation(
        id=UUID(str(row["id"])),
        workspace_id=UUID(str(row["workspace_id"])),
        user_id=UUID(str(row["user_id"])),
        title=str(row["title"]),
        created_at=_dt(row["created_at"]),
    )


def _parse_source(row: dict[str, Any]) -> MessageSource:
    return MessageSource(
        citation_label=str(row["citation_label"]),
        document_id=UUID(str(row["document_id"])) if row.get("document_id") else None,
        version_id=UUID(str(row["version_id"])) if row.get("version_id") else None,
        chunk_id=UUID(str(row["chunk_id"])) if row.get("chunk_id") else None,
        page_start=int(row["page_start"]) if row.get("page_start") is not None else None,
        page_end=int(row["page_end"]) if row.get("page_end") is not None else None,
        excerpt=str(row["excerpt"]),
    )


def _parse_message(
    row: dict[str, Any],
    sources: list[MessageSource],
) -> Message:
    return Message(
        id=UUID(str(row["id"])),
        conversation_id=UUID(str(row["conversation_id"])),
        workspace_id=UUID(str(row["workspace_id"])),
        role=MessageRole(str(row["role"])),
        content=str(row["content"]),
        model=str(row["model"]) if row.get("model") is not None else None,
        request_id=str(row["request_id"]) if row.get("request_id") is not None else None,
        state=str(row["state"]),
        latency_ms=int(row["latency_ms"]) if row.get("latency_ms") is not None else None,
        created_at=_dt(row["created_at"]),
        sources=sources,
    )


class SupabaseChatRepository:
    def __init__(self, client: SupabaseRestClient) -> None:
        self._client = client

    async def list_conversations(
        self,
        workspace_id: UUID,
        user_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> list[Conversation]:
        rows = await self._client.request(
            "GET",
            "/conversations",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "user_id": f"eq.{user_id}",
                "select": "id,workspace_id,user_id,title,created_at",
                "order": "created_at.desc",
                "limit": str(limit),
                "offset": str(offset),
            },
        )
        if not isinstance(rows, list):
            raise UpstreamError("Unexpected conversation response")
        return [_parse_conversation(row) for row in rows]

    async def get_conversation(
        self,
        workspace_id: UUID,
        conversation_id: UUID,
    ) -> Conversation | None:
        rows = await self._client.request(
            "GET",
            "/conversations",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "id": f"eq.{conversation_id}",
                "select": "id,workspace_id,user_id,title,created_at",
                "limit": "1",
            },
        )
        if not isinstance(rows, list) or not rows:
            return None
        return _parse_conversation(rows[0])

    async def create_conversation(
        self,
        workspace_id: UUID,
        title: str,
    ) -> dict[str, Any]:
        result = await self._client.request(
            "POST",
            "/rpc/create_conversation",
            json={"p_workspace_id": str(workspace_id), "p_title": title},
        )
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected conversation response")
        return result

    async def validate_documents(
        self,
        workspace_id: UUID,
        document_ids: list[UUID],
    ) -> bool:
        if not document_ids:
            return True
        joined = ",".join(str(item) for item in document_ids)
        rows = await self._client.request(
            "GET",
            "/documents",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "id": f"in.({joined})",
                "select": "id",
                "limit": str(len(document_ids)),
            },
        )
        if not isinstance(rows, list):
            raise UpstreamError("Unexpected document response")
        found = {str(row["id"]) for row in rows}
        return found == {str(item) for item in document_ids}

    async def list_messages(
        self,
        workspace_id: UUID,
        conversation_id: UUID,
        *,
        limit: int,
    ) -> list[Message]:
        rows = await self._client.request(
            "GET",
            "/messages",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "conversation_id": f"eq.{conversation_id}",
                "select": (
                    "id,conversation_id,workspace_id,role,content,model,request_id,"
                    "state,latency_ms,created_at"
                ),
                "order": "created_at.asc",
                "limit": str(limit),
            },
        )
        if not isinstance(rows, list):
            raise UpstreamError("Unexpected message response")
        if not rows:
            return []

        ids = ",".join(str(row["id"]) for row in rows)
        source_rows = await self._client.request(
            "GET",
            "/message_sources",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "message_id": f"in.({ids})",
                "select": (
                    "message_id,citation_label,document_id,version_id,chunk_id,"
                    "page_start,page_end,excerpt"
                ),
                "order": "citation_label.asc",
            },
        )
        by_message: dict[str, list[MessageSource]] = {}
        if isinstance(source_rows, list):
            for source_row in source_rows:
                key = str(source_row["message_id"])
                by_message.setdefault(key, []).append(_parse_source(source_row))
        return [_parse_message(row, by_message.get(str(row["id"]), [])) for row in rows]

    async def save_user_message(
        self,
        conversation_id: UUID,
        content: str,
        client_request_id: str | None,
    ) -> dict[str, Any]:
        result = await self._client.request(
            "POST",
            "/rpc/save_user_message",
            json={
                "p_conversation_id": str(conversation_id),
                "p_content": content,
                "p_client_request_id": client_request_id,
            },
        )
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected message response")
        return result

    async def save_assistant_answer(
        self,
        conversation_id: UUID,
        *,
        content: str,
        model: str,
        request_id: str,
        state: str,
        latency_ms: int,
        sources: list[dict[str, object]],
    ) -> dict[str, Any]:
        result = await self._client.request(
            "POST",
            "/rpc/save_assistant_answer",
            json={
                "p_conversation_id": str(conversation_id),
                "p_content": content,
                "p_model": model,
                "p_request_id": request_id,
                "p_state": state,
                "p_latency_ms": latency_ms,
                "p_sources": sources,
            },
        )
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected message response")
        return result

    async def upsert_feedback(
        self,
        workspace_id: UUID,
        message_id: UUID,
        rating: int,
        comment: str | None,
    ) -> dict[str, Any]:
        result = await self._client.request(
            "POST",
            "/rpc/upsert_feedback",
            json={
                "p_workspace_id": str(workspace_id),
                "p_message_id": str(message_id),
                "p_rating": rating,
                "p_comment": comment,
            },
        )
        if not isinstance(result, dict):
            raise UpstreamError("Unexpected feedback response")
        return result

    async def match_chunks(
        self,
        workspace_id: UUID,
        query_embedding: str,
        document_ids: list[UUID] | None,
        top_k: int,
        min_similarity: float,
    ) -> list[RetrievedChunk]:
        result = await self._client.request(
            "POST",
            "/rpc/match_document_chunks",
            json={
                "p_workspace_id": str(workspace_id),
                "p_query_embedding": query_embedding,
                "p_document_ids": ([str(item) for item in document_ids] if document_ids else None),
                "p_top_k": top_k,
                "p_min_similarity": min_similarity,
            },
        )
        if not isinstance(result, list):
            raise UpstreamError("Unexpected retrieval response")
        return [
            RetrievedChunk(
                chunk_id=UUID(str(row["chunk_id"])),
                workspace_id=UUID(str(row["workspace_id"])),
                document_id=UUID(str(row["document_id"])),
                version_id=UUID(str(row["version_id"])),
                version=int(row["version"]),
                document_title=str(row["document_title"]),
                chunk_index=int(row["chunk_index"]),
                page_start=int(row["page_start"]) if row.get("page_start") is not None else None,
                page_end=int(row["page_end"]) if row.get("page_end") is not None else None,
                text=str(row["text"]),
                similarity=float(row["similarity"]),
            )
            for row in result
        ]

    async def match_chunks_hybrid(
        self,
        workspace_id: UUID,
        query_embedding: str,
        query_text: str,
        document_ids: list[UUID] | None,
        top_k: int,
        min_similarity: float,
        lexical_weight: float,
    ) -> list[RetrievedChunk]:
        result = await self._client.request(
            "POST",
            "/rpc/match_document_chunks_hybrid",
            json={
                "p_workspace_id": str(workspace_id),
                "p_query_embedding": query_embedding,
                "p_query_text": query_text,
                "p_document_ids": ([str(item) for item in document_ids] if document_ids else None),
                "p_top_k": top_k,
                "p_min_similarity": min_similarity,
                "p_lexical_weight": lexical_weight,
            },
        )
        if not isinstance(result, list):
            raise UpstreamError("Unexpected retrieval response")
        return [
            RetrievedChunk(
                chunk_id=UUID(str(row["chunk_id"])),
                workspace_id=UUID(str(row["workspace_id"])),
                document_id=UUID(str(row["document_id"])),
                version_id=UUID(str(row["version_id"])),
                version=int(row["version"]),
                document_title=str(row["document_title"]),
                chunk_index=int(row["chunk_index"]),
                page_start=int(row["page_start"]) if row.get("page_start") is not None else None,
                page_end=int(row["page_end"]) if row.get("page_end") is not None else None,
                text=str(row["text"]),
                similarity=float(row["similarity"]),
            )
            for row in result
        ]

    async def verify_chunks(
        self,
        workspace_id: UUID,
        chunk_ids: list[UUID],
    ) -> set[UUID]:
        if not chunk_ids:
            return set()
        result = await self._client.request(
            "POST",
            "/rpc/verify_accessible_chunks",
            json={
                "p_workspace_id": str(workspace_id),
                "p_chunk_ids": [str(item) for item in chunk_ids],
            },
        )
        if not isinstance(result, list):
            return set()
        return {UUID(str(item)) for item in result}

    @staticmethod
    def parse_feedback(result: dict[str, Any]) -> FeedbackResult:
        return FeedbackResult(
            id=UUID(str(result["id"])),
            message_id=UUID(str(result["message_id"])),
            rating=int(result["rating"]),
            comment=str(result["comment"]) if result.get("comment") is not None else None,
            updated_at=_dt(result["updated_at"]),
        )
