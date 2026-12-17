# Runbook — Ingestion and jobs

## Local stack
1. `make bootstrap` (checks tools, creates `.env` if absent)
2. `supabase start`
3. `make up` (Redis on loopback; set `REDIS_PORT` if 6379 is taken)
4. `make api`, `pnpm --filter @documind/web dev`, `make dispatcher`, `make worker`
5. `scripts/make_fixtures.py` generates synthetic fixtures.

## Symptoms and checks

### Document stuck in `queued` or `processing`
- Check dispatcher log (`documind.dispatcher`) for `outbox_publish_failed`.
- Check Redis: the compose service binds loopback only and persists with AOF.
- Run `make reconcile` to requeue expired worker/outbox leases.
- Inspect job via `GET /api/v1/workspaces/{wid}/jobs/{jid}` (safe fields only).

### Document `failed`
- `safe_error_code` is intentionally generic: `scan_only_pdf`, `encrypted_pdf`,
  `too_many_pages`, `extraction_limit_exceeded`, `unsupported_encoding`,
  `storage_object_missing`, `embedding_failed`, `lease_expired`, `internal_error`.
- Fix the cause and call `POST .../documents/{did}/retry` (only `failed` documents
  are retryable; repeated retry returns 409).
- Permanent failures (invalid/encrypted/scan-only) are not automatically retried;
  transient failures are retried up to 3 attempts with outbox backoff.

### Worker crash or stale lease
- Worker claims increment attempts and hold a lease. Expired leases are handled by
  `python -m documind.workers.reconciler` (or `make reconcile`), which either requeues
  the job (inserting a new outbox event) or fails it after max attempts.
- Outbox events whose publish lease expired are made available again.

### Deletion stuck
- `DELETE document` first marks `deleting`, cancels pending/running jobs and outbox
  events, removes the Storage object, then deletes the row (cascading chunks/sources).
- If Storage deletion fails, the API returns 502 and the document remains `deleting`
  and excluded from retrieval; repeating DELETE retries the cleanup.

### Missing local models
- Embeddings: `uv sync --directory apps/api --extra ml` (downloads
  `intfloat/multilingual-e5-small` once).
- Generation: `ollama serve` and `ollama pull qwen3:4b` (or set `OLLAMA_MODEL`).
  This machine used `qwen3:4b` because `qwen3:8b` exceeded free disk space.
- Verify readiness: `GET /health/ready` (model metadata only, no secrets).

### Reindex / model change
- Embedding dimension is a schema contract (384). Changing model/dimension requires
  new migration and re-embedding all active versions; retrieval filters only chunks
  whose version matches the active document version. Never mix providers silently.

### Logs and metrics
- Logs are JSON lines with `request_id`/`job_id`; no document text, prompts, tokens or
  signed URLs are logged.
- `GET /metrics` exposes low-cardinality Prometheus text counters (disabled when
  `METRICS_ENABLED=false`).
- Rate limits return HTTP 429 `code=rate_limited` (per-user sliding window, in-process).


## Improvements (Phase 7)
- OCR: scanned PDFs with no extractable text are OCR'd via `pypdfium2` +
  `pytesseract` when `OCR_ENABLED=true` and the optional `ocr` extra
  (`uv sync --directory apps/api --extra ocr`) plus the `tesseract` binary
  (e.g. `brew install tesseract` / `apt-get install tesseract-ocr`) are present.
  Without them, the document fails clearly as `scan_only_pdf`; language is
  `OCR_LANGUAGE` (default `eng`).
- Hybrid retrieval: `HYBRID_SEARCH_ENABLED=true` uses
  `match_document_chunks_hybrid` (vector cosine + bounded lexical `ts_rank_cd`
  boost, `HYBRID_LEXICAL_WEIGHT=0.15`) with the same membership/document-scope/
  ready-version checks and threshold.
- Provisional streaming: Ollama streams JSON-mode chunks; the API emits `delta`
  SSE events (marked provisional/reset on repair) while `final` remains the only
  validated persisted answer. Disable with `PROVISIONAL_STREAM_ENABLED=false`.
- Least-privilege DB roles: `documind_worker` (claim/progress/fail/complete RPCs)
  and `documind_dispatcher` (outbox claim/mark/reconcile RPCs) have no table
  privileges; workers connect then `SET ROLE` (local membership granted to
  postgres; cloud login roles should be members or connect directly).
- Shared Redis limiter/metrics: set `RATE_LIMIT_BACKEND=redis` and
  `METRICS_BACKEND=redis` for multi-instance; falls back to memory with a safe
  warning on Redis errors. Defaults stay `memory` for standalone resilience.
