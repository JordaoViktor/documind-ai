# Interview Guide (self-study)

Concise prompts and answers to defend the codebase honestly.

## Python async vs sync / GIL
- FastAPI endpoints use async I/O for network/DB calls; CPU-heavy parsing and model
  inference run in `asyncio.to_thread` with a per-process inference semaphore, and
  ingestion runs in Celery workers. The GIL limits CPU-bound Python threading; embeddings
  release the GIL in native code, and worker processes isolate CPU work anyway.
- Embedding model loads lazily per process (API and worker each load one; RAM trade-off
  documented). Bounded concurrency prevents accidental parallel model calls.

## Pydantic and settings
- `Settings` is typed via pydantic-settings, exposes `SecretStr` for secrets (not in
  repr), validates log level/chunk bounds, and switches providers only through
  server-side config. Request schemas validate lengths, enums and UUIDs; responses use
  explicit models.

## Transactions, RLS and tenancy
- All exposed tables have RLS enabled. User operations use the caller JWT through
  PostgREST/Storage so policies enforce workspace membership and roles.
- Private schema holds ingestion jobs/outbox; helper functions are `security definer`
  with pinned `search_path`; grants are explicit (anon revoked). RPCs check membership
  inside. Composite FKs keep workspace consistency across documents/versions/chunks/
  messages/sources.
- Tested with two independent users/workspaces (workspace/document/membership/
  conversation/storage/retrieval isolation) plus cross-tenant RPC calls.

## Vectors and embeddings
- Postgres/pgvector column is fixed `vector(384)`; model/revision/dimension are stored
  on document versions and mismatch fails fast. Multilingual E5 uses `query:` and
  `passage:` prefixes with normalized vectors. Retrieval starts exact cosine search
  (no ANN index yet) and is RPC-scoped to workspace/package plus active ready version.
- Threshold was calibrated with measurements (see `docs/evaluation.md`); fake
  embeddings exist only for deterministic tests/CI and are labeled as such.

## Chunking
- Chunk size/overlap bound prompt size and improve recall precision; PDF pages are
  never mixed and page ranges are stored per chunk. Token counts are a conservative
  word/punctuation proxy, documented as an approximation.

## LangGraph vs plain function
- The graph encodes explicit nodes/edges for retrieve → evidence check → generate →
  validate with bounded retries/abstention; it makes state visible and testable and
  prevents agent loops. The scope (workspace/user) is trusted runtime input, never
  model output; the graph is read-only with no shell/network tools.

## Celery redelivery, idempotency and outbox
- PostgreSQL stores canonical job state; an outbox event is created atomically with the
  job. Dispatcher publishes only a job UUID via Redis (`FOR UPDATE SKIP LOCKED` claims
  + lease + bounded backoff). Celery uses late ACK, prefetch 1, time limits. Duplicate
  deliveries are safe: claim checks terminal/active-lease states; completion is atomic
  and lease-checked; deletion cancels jobs and blocks reactivation. At-least-once, not
  exactly-once. Reconciler requeues expired leases and orphaned outbox leases.

## Auth vs authorization
- Supabase Auth handles identity. API verifies JWT signature/issuer/audience/expiry
  (HS256 only when local secret configured, otherwise JWKS) and derives `sub`; it never
  trusts browser role claims. Authorization is membership/role checks inside RLS and
  RPCs, plus role checks in use cases; 404 is used where object existence must not leak.

## Prompt injection and citations
- Uploaded text is untrusted evidence; prompt wraps escaped sources with explicit
  data-only rules. The model returns structured JSON; server validates citation labels
  against retrieved rows, rejects unknown/empty citations, allows one repair attempt and
  abstains otherwise. Server assembles final citation objects and re-verifies chunk
  access before persisting/delivering. Injection is mitigated, not claimed impossible;
  grounding is evaluated separately.

## Local vs cloud cost
- Default local path requires no paid API accounts: local Supabase, Redis, Ollama,
  Sentence Transformers. One-time model downloads need internet. Cloud Terraform is
  optional/Phase 6 and requires explicit approval; no hosted inference is configured.

## Docker networking and ops
- Compose publishes Redis on loopback (`REDIS_PORT` override). Ollama stays host-native
  and server-configured (`127.0.0.1:11434` on host, `host.docker.internal` for
  containers); never user-supplied. Readiness reports model metadata only.
- Structured JSON logs carry request/job IDs; low-cardinality metrics exposed via
  `/metrics`; rate limiting returns 429. In-process limiter/metrics are single-instance
  limitations—a shared store is needed when scaling out.

## CI design
- GitHub Actions (read-only permissions) runs backend lint/types/unit, frontend
  lint/types/tests/build, real Supabase/Redis integration + security tests, Playwright
  E2E with fake providers, and Docker builds. No cloud credentials or paid APIs.

## Rejected alternatives
- Extra microservices/vector DB: unnecessary for this scope and duplicated Supabase
  Postgres. Alembic alongside Supabase migrations: two schema sources of truth.
  Paid LangSmith/OpenAI: violates local-first/no-paid default. Autonomous multi-agent
  demo: higher risk without grounding; a small typed graph is easier to validate.
