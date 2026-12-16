"""Conversation, message and citation models."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class Conversation(BaseModel):
    id: UUID
    workspace_id: UUID
    user_id: UUID
    title: str
    created_at: datetime


class MessageSource(BaseModel):
    citation_label: str
    document_id: UUID | None = None
    version_id: UUID | None = None
    chunk_id: UUID | None = None
    page_start: int | None = None
    page_end: int | None = None
    excerpt: str


class Message(BaseModel):
    id: UUID
    conversation_id: UUID
    workspace_id: UUID
    role: MessageRole
    content: str
    model: str | None = None
    request_id: str | None = None
    state: str
    latency_ms: int | None = None
    created_at: datetime
    sources: list[MessageSource] = Field(default_factory=list)


class Citation(BaseModel):
    label: str
    document_id: UUID
    document_title: str
    version: int
    version_id: UUID
    chunk_id: UUID
    page_start: int | None
    page_end: int | None
    excerpt: str


class FinalAnswerEvent(BaseModel):
    answer: str
    grounded: bool
    citations: list[Citation]
    request_id: str
    timings: dict[str, int]
    message_id: UUID | None = None
    conversation_id: UUID
    model: str


class FeedbackRequest(BaseModel):
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=2000)


class FeedbackResult(BaseModel):
    id: UUID
    message_id: UUID
    rating: int
    comment: str | None = None
    updated_at: datetime
