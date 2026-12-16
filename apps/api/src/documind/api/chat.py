"""Conversation, SSE question and feedback endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from documind.api.deps import CurrentUser, RateLimited, get_chat_service
from documind.application.chat import ChatService
from documind.domain.chat import (
    Conversation,
    FeedbackRequest,
    FeedbackResult,
    Message,
)

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["chat"])


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    document_ids: list[UUID] | None = None
    client_request_id: str | None = Field(default=None, max_length=128)


@router.get("/conversations", response_model=list[Conversation])
async def list_conversations(
    workspace_id: UUID,
    user: CurrentUser,
    service: Annotated[ChatService, Depends(get_chat_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> list[Conversation]:
    return await service.list_conversations(
        workspace_id,
        user.id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/conversations",
    response_model=Conversation,
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    workspace_id: UUID,
    user: CurrentUser,
    _rate: RateLimited,
    service: Annotated[ChatService, Depends(get_chat_service)],
    payload: ConversationCreate | None = None,
) -> Conversation:
    title = (payload.title.strip() if payload and payload.title else "") or "New conversation"
    return await service.create_conversation(workspace_id, title)


@router.get("/conversations/{conversation_id}/messages", response_model=list[Message])
async def list_messages(
    workspace_id: UUID,
    conversation_id: UUID,
    user: CurrentUser,
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> list[Message]:
    return await service.list_messages(workspace_id, user.id, conversation_id)


@router.post("/conversations/{conversation_id}/messages")
async def ask_question(
    workspace_id: UUID,
    conversation_id: UUID,
    payload: QuestionRequest,
    user: CurrentUser,
    _rate: RateLimited,
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> StreamingResponse:
    prepared = await service.prepare_question(
        workspace_id,
        user.id,
        conversation_id,
        payload.question,
        payload.document_ids,
        payload.client_request_id,
    )
    return StreamingResponse(
        service.stream_prepared(prepared),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/messages/{message_id}/feedback", response_model=FeedbackResult)
async def upsert_feedback(
    workspace_id: UUID,
    message_id: UUID,
    payload: FeedbackRequest,
    user: CurrentUser,
    _rate: RateLimited,
    service: Annotated[ChatService, Depends(get_chat_service)],
) -> FeedbackResult:
    return await service.upsert_feedback(
        workspace_id,
        user.id,
        message_id,
        payload.rating,
        payload.comment,
    )
