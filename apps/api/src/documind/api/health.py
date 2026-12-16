"""Health endpoints. Liveness must not depend on LLM or external services."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from documind.settings import get_settings

router = APIRouter(tags=["health"])


class LiveResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadyResponse(BaseModel):
    status: Literal["ok", "degraded"]
    checks: dict[str, str]


@router.get("/health/live", response_model=LiveResponse)
async def live() -> LiveResponse:
    return LiveResponse()


@router.get("/health/ready", response_model=ReadyResponse)
async def ready() -> ReadyResponse:
    settings = get_settings()
    checks = {
        "config": "ok",
        "llm": f"configured:{settings.llm_provider}",
        "embeddings": f"configured:{settings.embedding_provider}",
        "llm_model": settings.ollama_model
        if settings.llm_provider == "ollama"
        else settings.llm_provider,
        "embedding_model": (
            settings.embedding_model
            if settings.embedding_provider == "sentence_transformers"
            else settings.embedding_provider
        ),
    }
    return ReadyResponse(status="ok", checks=checks)
