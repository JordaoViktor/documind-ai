"""Application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed, validated configuration shared by API and workers."""

    model_config = SettingsConfigDict(
        env_file=None,
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["local", "test", "ci", "dev", "staging", "production"] = "local"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    web_origin: str = "http://localhost:3000"

    supabase_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:54321")
    supabase_publishable_key: str = ""
    supabase_service_role_key: SecretStr = SecretStr("")
    supabase_jwt_issuer: str = "http://127.0.0.1:54321/auth/v1"
    supabase_jwt_audience: str = "authenticated"
    supabase_jwks_url: str = "http://127.0.0.1:54321/auth/v1/.well-known/jwks.json"
    supabase_jwt_secret: SecretStr = SecretStr("")

    worker_database_url: SecretStr = SecretStr("")
    dispatcher_database_url: SecretStr = SecretStr("")
    redis_url: str = "redis://127.0.0.1:6379/0"

    storage_provider: Literal["supabase", "s3"] = "supabase"
    storage_bucket: str = "documents"

    llm_provider: Literal["ollama", "fake"] = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:8b"
    llm_max_output_tokens: int = Field(default=512, ge=64, le=4096)
    llm_temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    llm_timeout_seconds: float = Field(default=120.0, ge=5.0, le=600.0)
    llm_disable_thinking: bool = True
    retrieval_top_k: int = Field(default=8, ge=1, le=20)
    retrieval_min_similarity: float = Field(default=0.79, ge=0.0, le=1.0)
    hybrid_search_enabled: bool = True
    hybrid_lexical_weight: float = Field(default=0.15, ge=0.0, le=1.0)
    provisional_stream_enabled: bool = True
    graph_max_retries: int = Field(default=1, ge=0, le=1)
    max_question_chars: int = Field(default=2000, ge=1, le=4000)
    max_context_chars: int = Field(default=8000, ge=500, le=50000)
    sse_heartbeat_seconds: float = Field(default=10.0, ge=0.5, le=60.0)
    message_history_limit: int = Field(default=200, ge=1, le=500)

    embedding_provider: Literal["sentence_transformers", "fake"] = "sentence_transformers"
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_dimension: int = Field(default=384, ge=1)
    embedding_revision: str = "main"
    embedding_batch_size: int = Field(default=32, ge=1, le=256)
    embedding_query_prefix: str = "query: "
    embedding_document_prefix: str = "passage: "
    chunk_size_tokens: int = Field(default=250, ge=50, le=400)
    chunk_overlap_tokens: int = Field(default=40, ge=0, le=200)
    max_extracted_chars: int = Field(default=2_000_000, ge=1000)
    worker_lease_seconds: int = Field(default=120, ge=10, le=3600)
    outbox_batch_size: int = Field(default=20, ge=1, le=200)
    outbox_lease_seconds: int = Field(default=30, ge=5, le=600)
    outbox_max_attempts: int = Field(default=10, ge=1, le=100)
    outbox_backoff_base_seconds: int = Field(default=2, ge=1, le=60)
    dispatcher_poll_seconds: float = Field(default=0.5, ge=0.1, le=60)

    allow_paid_providers: bool = False
    rate_limit_enabled: bool = True
    rate_limit_backend: Literal["memory", "redis"] = "memory"
    rate_limit_requests: int = Field(default=120, ge=1, le=10000)
    rate_limit_window_seconds: int = Field(default=60, ge=1)
    metrics_enabled: bool = True
    metrics_backend: Literal["memory", "redis"] = "memory"
    reconcile_interval_seconds: float = Field(default=60.0, ge=5.0, le=3600.0)
    reconcile_batch_size: int = Field(default=100, ge=1, le=1000)
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1)
    max_pdf_pages: int = Field(default=200, ge=1)
    ocr_enabled: bool = True
    ocr_language: str = "eng"
    log_level: str = "INFO"

    @field_validator("chunk_overlap_tokens")
    @classmethod
    def _validate_overlap(cls, value: int, info: object) -> int:
        data = getattr(info, "data", {})
        chunk_size = data.get("chunk_size_tokens", 250)
        if value >= chunk_size:
            msg = "chunk_overlap_tokens must be smaller than chunk_size_tokens"
            raise ValueError(msg)
        return value

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        normalized = value.upper()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if normalized not in allowed:
            msg = f"log_level must be one of {sorted(allowed)}"
            raise ValueError(msg)
        return normalized

    @property
    def is_local(self) -> bool:
        return self.app_env in {"local", "test", "ci"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
