# Architecture

DocuMind AI is a modular monolith with a FastAPI API, Celery workers and a Next.js
frontend, backed by a single local/hosted Supabase project (Auth, PostgreSQL +
pgvector, private Storage) and Redis as the Celery broker.

```mermaid
flowchart LR
  U[User] --> W[Next.js UI]
  W --> A[Supabase Auth]
  W -->|Bearer JWT / SSE| API[FastAPI]
  API -->|Caller JWT + RLS| DB[(PostgreSQL + pgvector)]
  API --> S[(Private Storage)]
  API -->|enqueue RPC| DB
  DISP[Outbox dispatcher] -->|claim outbox| DB
  DISP -->|job UUID| R[Redis]
  R --> C[Celery worker]
  C --> S
  C --> E[Embeddings]
  C -->|atomic complete RPC| DB
  API --> G[LangGraph query graph]
  G --> E
  G -->|authorized retrieval RPC| DB
  G --> L[Ollama on host]
```

## Boundaries

- `domain`: entities, roles and status models.
- `application`: use cases (workspaces, documents, chat streaming, feedback).
- `infrastructure`: Supabase REST/storage adapters, JWT verification, Ollama and
  embedding providers, structured logging, metrics.
- `rag`: extraction, page-aware chunking, prompt construction, citation validation,
  LangGraph workflow.
- `workers`: Celery task, transactional outbox dispatcher, lease reconciler.

## Trust and data flow

1. Browser authenticates with Supabase Auth (SSR cookies). API verifies JWT
   signature/issuer/audience/expiry and derives identity from `sub`.
2. Uploads run with the caller JWT: metadata inserts and Storage writes are enforced
   by RLS/Storage policies. The API validates extension/magic bytes/size/pages, writes
   to a bounded temporary file and computes SHA-256.
3. `enqueue_ingestion` atomically sets document `queued`, creates a job and inserts an
   outbox event. Dispatcher publishes only job UUIDs to Redis; workers claim with
   leases/heartbeats and idempotent state transitions.
4. Worker downloads via DB-derived key, extracts text preserving PDF pages, chunks
   (250 token-proxy target, 40 overlap, pages never mixed), embeds in batches and
   atomically activates the version in `complete_ingestion_job`.
5. Retrieval calls `match_document_chunks` with the caller JWT: membership, requested
   document IDs, ready status and active version are checked; cosine search starts
   exact (no ANN index yet). The graph builds bounded escaped evidence, calls Ollama
   in JSON mode, validates citations, allows one repair retry, re-verifies source
   access and persists the answer atomically with sources.
6. SSE streams status stages and heartbeats, but only the validated `final` answer is
   delivered to the UI.

## Trade-offs

- Single PostgreSQL instance (Supabase) and no separate vector database.
- PostgreSQL is the source of truth for jobs; Redis delivery is at-least-once.
- Local worker/dispatcher currently use the local Postgres URL with narrow
  security-definer RPCs; dedicated least-privilege login roles are roadmap hardening.
- API and worker each load an embedding model instance; local only.
- In-process rate limiter and metrics are per instance; a shared Redis limiter is
  needed for horizontal scaling.
