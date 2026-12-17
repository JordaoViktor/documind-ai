"""Chat use cases: conversations, SSE answer streaming, persistence and feedback."""

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from documind.api.errors import AppError, NotFoundError, UpstreamError
from documind.domain.chat import Conversation, FeedbackResult, Message
from documind.infrastructure.embeddings import EmbeddingProvider
from documind.infrastructure.llm import GenerationRequest, LLMProvider
from documind.rag.graph import build_query_graph
from documind.rag.prompts import RetrievedChunk
from documind.rag.validation import abstention_message
from documind.settings import Settings

logger = logging.getLogger("documind.chat")


@dataclass(frozen=True, slots=True)
class PreparedQuestion:
    request_id: str
    workspace_id: UUID
    user_id: UUID
    conversation_id: UUID
    question: str
    document_ids: list[UUID] | None
    started_at: float


def _sse(event: str, payload: dict[str, object]) -> str:
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    return f"event: {event}\ndata: {data}\n\n"


def _parse_timestamp(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


class ChatRepository(Protocol):
    async def list_conversations(
        self,
        workspace_id: UUID,
        user_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> list[Conversation]: ...

    async def get_conversation(
        self,
        workspace_id: UUID,
        conversation_id: UUID,
    ) -> Conversation | None: ...

    async def create_conversation(
        self,
        workspace_id: UUID,
        title: str,
    ) -> dict[str, Any]: ...

    async def validate_documents(
        self,
        workspace_id: UUID,
        document_ids: list[UUID],
    ) -> bool: ...

    async def list_messages(
        self,
        workspace_id: UUID,
        conversation_id: UUID,
        *,
        limit: int,
    ) -> list[Message]: ...

    async def save_user_message(
        self,
        conversation_id: UUID,
        content: str,
        client_request_id: str | None,
    ) -> dict[str, Any]: ...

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
    ) -> dict[str, Any]: ...

    async def match_chunks(
        self,
        workspace_id: UUID,
        query_embedding: str,
        document_ids: list[UUID] | None,
        top_k: int,
        min_similarity: float,
    ) -> list[RetrievedChunk]: ...

    async def match_chunks_hybrid(
        self,
        workspace_id: UUID,
        query_embedding: str,
        query_text: str,
        document_ids: list[UUID] | None,
        top_k: int,
        min_similarity: float,
        lexical_weight: float,
    ) -> list[RetrievedChunk]: ...

    async def verify_chunks(
        self,
        workspace_id: UUID,
        chunk_ids: list[UUID],
    ) -> set[UUID]: ...

    async def upsert_feedback(
        self,
        workspace_id: UUID,
        message_id: UUID,
        rating: int,
        comment: str | None,
    ) -> dict[str, Any]: ...

    def parse_feedback(self, result: dict[str, Any]) -> FeedbackResult: ...


class ChatService:
    def __init__(
        self,
        repository: ChatRepository,
        embedding_provider: EmbeddingProvider,
        llm_provider: LLMProvider,
        settings: Settings,
    ) -> None:
        self._repo = repository
        self._embeddings = embedding_provider
        self._llm = llm_provider
        self._settings = settings
        self._inference_lock = asyncio.Semaphore(1)

    async def list_conversations(
        self,
        workspace_id: UUID,
        user_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> list[Conversation]:
        return await self._repo.list_conversations(
            workspace_id,
            user_id,
            limit=limit,
            offset=offset,
        )

    async def create_conversation(
        self,
        workspace_id: UUID,
        title: str,
    ) -> Conversation:
        result = await self._repo.create_conversation(workspace_id, title)
        if not result.get("ok"):
            error = str(result.get("error", "unknown"))
            if error == "not_found":
                raise NotFoundError("Workspace not found")
            raise AppError(422, "invalid_conversation", "Could not create conversation")
        return Conversation(
            id=UUID(str(result["id"])),
            workspace_id=UUID(str(result["workspace_id"])),
            user_id=UUID(str(result["user_id"])),
            title=str(result["title"]),
            created_at=_parse_timestamp(result["created_at"]),
        )

    async def list_messages(
        self,
        workspace_id: UUID,
        user_id: UUID,
        conversation_id: UUID,
    ) -> list[Message]:
        conversation = await self._repo.get_conversation(workspace_id, conversation_id)
        if conversation is None or conversation.user_id != user_id:
            raise NotFoundError("Conversation not found")
        return await self._repo.list_messages(
            workspace_id,
            conversation_id,
            limit=self._settings.message_history_limit,
        )

    async def prepare_question(
        self,
        workspace_id: UUID,
        user_id: UUID,
        conversation_id: UUID,
        question: str,
        document_ids: list[UUID] | None,
        client_request_id: str | None,
    ) -> PreparedQuestion:
        cleaned_question = question.strip()
        if not cleaned_question:
            raise AppError(422, "validation_error", "Question must not be blank")
        if len(cleaned_question) > self._settings.max_question_chars:
            raise AppError(422, "validation_error", "Question is too long")
        conversation = await self._repo.get_conversation(workspace_id, conversation_id)
        if conversation is None or conversation.user_id != user_id:
            raise NotFoundError("Conversation not found")
        scoped_ids = list(dict.fromkeys(document_ids or [])) or None
        if scoped_ids is not None:
            valid = await self._repo.validate_documents(workspace_id, scoped_ids)
            if not valid:
                raise NotFoundError("Document not found")
        saved = await self._repo.save_user_message(
            conversation_id,
            cleaned_question,
            client_request_id,
        )
        if not saved.get("ok"):
            error = str(saved.get("error", "unknown"))
            if error == "not_found":
                raise NotFoundError("Conversation not found")
            raise AppError(422, "validation_error", "Could not save question")
        return PreparedQuestion(
            request_id=uuid.uuid4().hex,
            workspace_id=workspace_id,
            user_id=user_id,
            conversation_id=conversation_id,
            question=cleaned_question,
            document_ids=scoped_ids,
            started_at=time.perf_counter(),
        )

    async def stream_prepared(self, prepared: PreparedQuestion) -> AsyncIterator[str]:
        queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()

        def emit(event: dict[str, object]) -> None:
            queue.put_nowait(event)

        async def retrieve(
            workspace_id: str,
            question: str,
            document_ids: list[str] | None,
        ) -> list[RetrievedChunk]:
            async with self._inference_lock:
                vector = await asyncio.to_thread(self._embeddings.embed_query, question)
            if len(vector) != self._settings.embedding_dimension:
                raise ValueError("embedding dimension mismatch")
            vector_text = json.dumps(vector, separators=(",", ":"))
            scoped = [UUID(item) for item in document_ids] if document_ids else None
            if self._settings.hybrid_search_enabled:
                return await self._repo.match_chunks_hybrid(
                    UUID(workspace_id),
                    vector_text,
                    question,
                    scoped,
                    self._settings.retrieval_top_k,
                    self._settings.retrieval_min_similarity,
                    self._settings.hybrid_lexical_weight,
                )
            return await self._repo.match_chunks(
                UUID(workspace_id),
                vector_text,
                scoped,
                self._settings.retrieval_top_k,
                self._settings.retrieval_min_similarity,
            )

        loop = asyncio.get_running_loop()

        async def generate(
            system_prompt: str,
            user_prompt: str,
            on_delta: Callable[[str], None],
        ) -> str:
            request = GenerationRequest(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=self._settings.llm_max_output_tokens,
                temperature=self._settings.llm_temperature,
            )

            def thread_on_delta(text: str) -> None:
                if self._settings.provisional_stream_enabled:
                    loop.call_soon_threadsafe(on_delta, text)

            async with self._inference_lock:
                return await asyncio.to_thread(
                    self._llm.generate_stream,
                    request,
                    thread_on_delta,
                )

        graph = build_query_graph(
            retrieve=retrieve,
            generate=generate,
            settings=self._settings,
        )
        initial_state: dict[str, object] = {
            "request_id": prepared.request_id,
            "workspace_id": str(prepared.workspace_id),
            "user_id": str(prepared.user_id),
            "conversation_id": str(prepared.conversation_id),
            "question": prepared.question,
            "document_ids": (
                [str(item) for item in prepared.document_ids] if prepared.document_ids else None
            ),
            "timings": {},
            "retry_count": 0,
        }
        task = asyncio.create_task(
            graph.ainvoke(
                initial_state,
                config={"configurable": {"emit": emit}},
            )
        )
        yield _sse("status", {"stage": "validating"})
        try:
            while True:
                if task.done() and queue.empty():
                    break
                getter: asyncio.Task[dict[str, object]] = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait(
                    {getter, task},
                    timeout=self._settings.sse_heartbeat_seconds,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if getter in done:
                    event = getter.result()
                    if "delta_reset" in event:
                        yield _sse("delta", {"text": "", "reset": True})
                    elif "delta" in event:
                        yield _sse("delta", {"text": str(event["delta"]), "reset": False})
                    else:
                        yield _sse("status", event)
                    continue
                getter.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await getter
                if task in done:
                    break
                yield ": heartbeat\n\n"

            while not queue.empty():
                event = queue.get_nowait()
                if "delta_reset" in event:
                    yield _sse("delta", {"text": "", "reset": True})
                elif "delta" in event:
                    yield _sse("delta", {"text": str(event["delta"]), "reset": False})
                else:
                    yield _sse("status", event)

            result: dict[str, Any] = await task
            answer = str(result.get("answer", abstention_message(prepared.question)))
            grounded = bool(result.get("grounded", False))
            citations = list(result.get("citations", []))
            timings = {
                key: int(value)
                for key, value in dict(result.get("timings", {})).items()
                if isinstance(value, (int, float))
            }

            chunk_ids = [
                UUID(str(citation["chunk_id"]))
                for citation in citations
                if isinstance(citation, dict) and citation.get("chunk_id")
            ]
            if chunk_ids:
                accessible = await self._repo.verify_chunks(
                    prepared.workspace_id,
                    chunk_ids,
                )
                if not set(chunk_ids).issubset(accessible):
                    answer = abstention_message(prepared.question)
                    grounded = False
                    citations = []

            elapsed_ms = int((time.perf_counter() - prepared.started_at) * 1000)
            timings["total_ms"] = elapsed_ms
            sources = [
                {
                    "document_id": citation.get("document_id"),
                    "version_id": citation.get("version_id"),
                    "chunk_id": citation.get("chunk_id"),
                    "page_start": citation.get("page_start"),
                    "page_end": citation.get("page_end"),
                    "citation_label": citation.get("label"),
                    "excerpt": citation.get("excerpt"),
                }
                for citation in citations
                if isinstance(citation, dict)
            ]
            saved = await self._repo.save_assistant_answer(
                prepared.conversation_id,
                content=answer,
                model=self._llm.model_name,
                request_id=prepared.request_id,
                state="complete",
                latency_ms=elapsed_ms,
                sources=sources,
            )
            message_id = UUID(str(saved["id"])) if saved.get("ok") and saved.get("id") else None
            final_payload: dict[str, object] = {
                "answer": answer,
                "grounded": grounded,
                "citations": citations,
                "request_id": prepared.request_id,
                "timings": timings,
                "message_id": str(message_id) if message_id else None,
                "conversation_id": str(prepared.conversation_id),
                "model": self._llm.model_name,
            }
            yield _sse("final", final_payload)
        except asyncio.CancelledError:
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
            elapsed_ms = int((time.perf_counter() - prepared.started_at) * 1000)
            with contextlib.suppress(Exception):
                await asyncio.shield(
                    self._repo.save_assistant_answer(
                        prepared.conversation_id,
                        content="",
                        model=self._llm.model_name,
                        request_id=prepared.request_id,
                        state="interrupted",
                        latency_ms=elapsed_ms,
                        sources=[],
                    )
                )
            raise
        except Exception as exc:
            if not task.done():
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
            logger.error(
                "chat_stream_failed request_id=%s error_type=%s",
                prepared.request_id,
                type(exc).__name__,
            )
            elapsed_ms = int((time.perf_counter() - prepared.started_at) * 1000)
            with contextlib.suppress(Exception):
                await self._repo.save_assistant_answer(
                    prepared.conversation_id,
                    content="",
                    model=self._llm.model_name,
                    request_id=prepared.request_id,
                    state="failed",
                    latency_ms=elapsed_ms,
                    sources=[],
                )
            yield _sse(
                "error",
                {
                    "code": "generation_failed",
                    "message": "Could not generate an answer",
                    "request_id": prepared.request_id,
                },
            )

    async def upsert_feedback(
        self,
        workspace_id: UUID,
        user_id: UUID,
        message_id: UUID,
        rating: int,
        comment: str | None,
    ) -> FeedbackResult:
        del user_id
        result = await self._repo.upsert_feedback(
            workspace_id,
            message_id,
            rating,
            comment,
        )
        if not result.get("ok"):
            error = str(result.get("error", "unknown"))
            if error == "not_found":
                raise NotFoundError("Message not found")
            if error == "invalid_rating":
                raise AppError(422, "validation_error", "Invalid rating")
            if error == "invalid_comment":
                raise AppError(422, "validation_error", "Comment is too long")
            raise UpstreamError("Could not save feedback")
        return self._repo.parse_feedback(result)
