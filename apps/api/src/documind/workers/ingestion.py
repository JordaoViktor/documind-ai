"""Ingestion processing logic invoked by Celery workers."""

import json
import logging
import os
import shutil
import socket
import tempfile
import uuid
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from documind.infrastructure.embeddings import EmbeddingProvider, create_embedding_provider
from documind.infrastructure.storage import StorageError, worker_storage_client
from documind.rag.chunking import chunk_document
from documind.rag.errors import IngestionError
from documind.rag.extraction import extract_document
from documind.settings import Settings, get_settings

logger = logging.getLogger("documind.worker")


class LeaseLostError(Exception):
    """Raised when the worker no longer owns the job lease."""


def _database_url(settings: Settings) -> str:
    url = settings.worker_database_url.get_secret_value()
    if not url:
        raise RuntimeError("WORKER_DATABASE_URL is not configured")
    return url


def _claim_job(
    conn: psycopg.Connection[Any], job_id: str, owner: str, settings: Settings
) -> dict[str, Any] | None:
    row = conn.execute(
        "select private.claim_ingestion_job(%s, %s, %s) as result",
        (job_id, owner, settings.worker_lease_seconds),
    ).fetchone()
    if row is None or not isinstance(row[0], dict):
        return None
    return row[0]


def _update_progress(
    conn: psycopg.Connection[Any],
    job_id: str,
    owner: str,
    stage: str,
    progress: dict[str, object],
    settings: Settings,
) -> None:
    row = conn.execute(
        "select private.update_ingestion_progress(%s, %s, %s, %s, %s) as ok",
        (job_id, owner, stage, Jsonb(progress), settings.worker_lease_seconds),
    ).fetchone()
    if row is None or row[0] is not True:
        raise LeaseLostError


def _fail_job(
    conn: psycopg.Connection[Any],
    job_id: str,
    owner: str,
    code: str,
    *,
    retryable: bool,
    attempts: int,
    settings: Settings,
) -> str:
    delay = min(
        300,
        settings.outbox_backoff_base_seconds * (2 ** max(attempts - 1, 0)),
    )
    row = conn.execute(
        "select private.fail_ingestion_job(%s, %s, %s, %s, %s) as action",
        (job_id, owner, code, retryable, delay),
    ).fetchone()
    if row is None or not isinstance(row[0], str):
        return "ignored"
    return row[0]


def _complete_job(
    conn: psycopg.Connection[Any],
    *,
    job_id: str,
    owner: str,
    metadata: dict[str, object],
    provider_metadata: Any,
    chunks_payload: list[dict[str, object]],
) -> str:
    row = conn.execute(
        """
        select private.complete_ingestion_job(
          %s, %s, %s, %s, %s, %s, %s, %s
        ) as result
        """,
        (
            job_id,
            owner,
            Jsonb(metadata),
            provider_metadata.provider,
            provider_metadata.model,
            provider_metadata.revision,
            provider_metadata.dimension,
            Jsonb(chunks_payload),
        ),
    ).fetchone()
    if row is None or not isinstance(row[0], str):
        return "ignored"
    return row[0]


def _embedding_text(vector: list[float]) -> str:
    return json.dumps(vector, separators=(",", ":"))


def _validate_vectors(vectors: list[list[float]], dimension: int) -> None:
    for vector in vectors:
        if len(vector) != dimension:
            raise IngestionError("embedding_dimension_mismatch", retryable=False)


def process_ingestion_job(
    job_id: str,
    *,
    settings: Settings | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    lease_owner: str | None = None,
) -> str:
    settings = settings or get_settings()
    owner = lease_owner or (f"worker:{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}")
    db_url = _database_url(settings)

    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("set role documind_worker")
        claim = _claim_job(conn, job_id, owner, settings)
        if claim is None or claim.get("status") != "claimed":
            status = str(claim.get("status")) if claim else "not_found"
            return status

        attempts = int(claim.get("attempts", 1))
        temp_dir = Path(tempfile.mkdtemp(prefix="documind-ingest-"))
        try:
            source_path = temp_dir / "source"
            try:
                provider = embedding_provider or create_embedding_provider(settings)
            except Exception as exc:
                raise IngestionError("embedding_provider_invalid", retryable=False) from exc

            _update_progress(
                conn,
                job_id,
                owner,
                "validating",
                {"stage": "validating"},
                settings,
            )
            storage = worker_storage_client(settings)
            storage.download_to_file(
                str(claim["storage_key"]),
                source_path,
                settings.max_upload_bytes,
            )

            _update_progress(
                conn,
                job_id,
                owner,
                "extracting",
                {"stage": "extracting"},
                settings,
            )
            extracted = extract_document(source_path, str(claim["mime_type"]), settings)
            chunks = chunk_document(extracted, settings)
            total_chunks = len(chunks)

            _update_progress(
                conn,
                job_id,
                owner,
                "embedding",
                {"chunks_total": total_chunks, "chunks_embedded": 0},
                settings,
            )

            vectors: list[list[float]] = []
            batch_size = settings.embedding_batch_size
            for start in range(0, total_chunks, batch_size):
                batch = chunks[start : start + batch_size]
                try:
                    batch_vectors = provider.embed_documents([chunk.text for chunk in batch])
                except IngestionError:
                    raise
                except Exception as exc:
                    raise IngestionError("embedding_failed", retryable=True) from exc
                _validate_vectors(batch_vectors, settings.embedding_dimension)
                if len(batch_vectors) != len(batch):
                    raise IngestionError("embedding_failed", retryable=True)
                vectors.extend(batch_vectors)
                _update_progress(
                    conn,
                    job_id,
                    owner,
                    "embedding",
                    {
                        "chunks_total": total_chunks,
                        "chunks_embedded": len(vectors),
                    },
                    settings,
                )

            _update_progress(
                conn,
                job_id,
                owner,
                "indexing",
                {
                    "chunks_total": total_chunks,
                    "chunks_embedded": len(vectors),
                    "chunks_indexed": 0,
                },
                settings,
            )
            chunks_payload: list[dict[str, object]] = [
                {
                    "chunk_index": chunk.chunk_index,
                    "page_start": chunk.page_start,
                    "page_end": chunk.page_end,
                    "text": chunk.text,
                    "token_count": chunk.token_count,
                    "embedding": _embedding_text(vector),
                    "metadata": {},
                }
                for chunk, vector in zip(chunks, vectors, strict=True)
            ]
            provider_metadata = provider.metadata
            result = _complete_job(
                conn,
                job_id=job_id,
                owner=owner,
                metadata={
                    **extracted.metadata,
                    "chunk_count": total_chunks,
                },
                provider_metadata=provider_metadata,
                chunks_payload=chunks_payload,
            )
            if result != "completed":
                logger.warning(
                    "ingestion_not_completed job_id=%s result=%s",
                    job_id,
                    result,
                )
            return result
        except LeaseLostError:
            logger.warning("ingestion_lease_lost job_id=%s", job_id)
            return "lease_lost"
        except IngestionError as exc:
            action = _fail_job(
                conn,
                job_id,
                owner,
                exc.code,
                retryable=exc.retryable,
                attempts=attempts,
                settings=settings,
            )
            logger.warning(
                "ingestion_failed job_id=%s code=%s action=%s",
                job_id,
                exc.code,
                action,
            )
            return action
        except StorageError as exc:
            action = _fail_job(
                conn,
                job_id,
                owner,
                exc.code,
                retryable=exc.retryable,
                attempts=attempts,
                settings=settings,
            )
            logger.warning(
                "ingestion_failed job_id=%s code=%s action=%s",
                job_id,
                exc.code,
                action,
            )
            return action
        except Exception as exc:
            action = _fail_job(
                conn,
                job_id,
                owner,
                "internal_error",
                retryable=True,
                attempts=attempts,
                settings=settings,
            )
            logger.error(
                "ingestion_internal_error job_id=%s error_type=%s action=%s",
                job_id,
                type(exc).__name__,
                action,
            )
            return action
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
