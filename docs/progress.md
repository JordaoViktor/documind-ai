# Progress Log

## Phase 0 — Inspect + foundation

Status: COMPLETE (verified 2026-12-16)

Toolchain: git 2.54.0, Docker 28.3.0, Supabase CLI 2.119.0, uv 0.13.16, Node
v24.22.2, pnpm 12.29.0, Python 3.12.16, Make 3.81. Added later: Ollama 0.40.22,
Terraform still optional/not installed.

Locked versions: FastAPI/Pydantic v2/Uvicorn/SQLAlchemy 2/psycopg 3/Celery/Redis/
LangGraph/pypdf/PyJWT (`apps/api/uv.lock`); ML extra sentence-transformers 5.7.0,
torch 2.15.0, transformers 5.27.1; Next.js 16.5.2, React 19.3.1, TypeScript 5.9.3,
Tailwind 4.3.5, TanStack Query 5.108.7, Supabase SSR 0.12.7 (`pnpm-lock.yaml`).

## Phase 1 — Auth + persistence

Status: COMPLETE (verified 2026-12-16)

Deliverables: Supabase migration with pgvector, composite FKs, private operational
schema, RLS, atomic `create_workspace`, private Storage bucket/policies; JWT verifier
(HS256 local or JWKS), error envelope + request ID, workspace API; Next.js Supabase
SSR clients/proxy, sign-in/sign-up page and workspace picker.

## Phase 2 — Ingestion

Status: COMPLETE (verified 2026-12-16)

Deliverables: upload validation + private Storage + transactional outbox + dispatcher
+ Redis/Celery worker; pypdf/TXT/Markdown extraction, page-aware chunking, batch
embeddings (fake for CI, sentence-transformers local), atomic version activation,
safe failure codes, retry and delete-race handling; job/document APIs and smoke script.

## Phase 3 — RAG

Status: COMPLETE (verified 2026-12-16)

Deliverables:
- Migration `20261216110000_phase3_rag.sql` + `20261216120000_phase3_feedback_workspace.sql`:
  authorized `match_document_chunks` (cosine pgvector, workspace membership, requested
  document validation, ready + active version only), `verify_accessible_chunks`,
  conversation/message persistence RPCs and workspace-bound feedback upsert.
- LangGraph query graph (`rag/graph.py`): retrieve → evidence check → bounded prompt →
  structured generation → citation validation with max 1 repair attempt → server-side
  citation assembly or localized abstention (EN/PT). Trusted workspace/user scope
  comes from runtime state, never model output.
- Prompt construction with escaped untrusted `<source>` blocks, context coupling to
  configured evidence labels and bounded context size.
- Ollama adapter (`/api/chat`, JSON mode, configurable server-side URL/model, timeouts,
  thinking disabled for Qwen3), deterministic fake LLM for CI, fake/Sentence
  Transformers embedding providers (query/passage prefixes, normalized 384 dims).
- Chat API: private conversation list/create, message history with sources, SSE
  question stream (`status` events, heartbeat comments, validated `final` only,
  `error` on failure), transactional assistant message + sources persistence,
  interrupted/failed state handling, and feedback upsert.
- Real RAG smoke `scripts/smoke_rag.py` (also `make smoke-rag`).

Verification:
- `make lint` / `make typecheck` — pass (mypy strict 0 issues, tsc).
- Backend unit (44) + integration (8) + security (3): 55 passed; frontend 1 passed.
- Real local verification on this machine (2026-12-16):
  - embeddings `intfloat/multilingual-e5-small` (384 dims) loaded and ran.
  - Ollama 0.40.22, model `qwen3:4b` (local `.env`; `qwen3:8b` suggested default
    could not be pulled because the machine had <10 GiB free disk; 4b downloaded).
  - `scripts/smoke_rag.py`: real PDF ingested via real Celery worker → question
    "How many annual leave days do employees receive?" answered `25 days` with
    grounded=true and citation `S1 leave_policy_en page 1`; unrelated question
    "What is the capital of France?" abstained (grounded=false, no citations).
  - Real similarity calibration on synthetic fixtures: related ~0.82-0.89,
    unrelated ~0.64-0.68 → default threshold 0.72 (documented; retune in Phase 5 eval).

Notes / trade-offs:
- API process and Celery worker each load an embedding model instance; RAM trade-off
  documented (~small model, bounded single inference semaphore per process).
- No persistent LangGraph checkpointer for P0; trusted scope in state only.
- Final SSE emits verified final only (no provisional delta tokens); status progress
  events and heartbeats satisfy the streaming contract safely.
- Local Docker Desktop required a restart after disk pressure; all data persisted.

## Phase 4 — Product UI

Status: PENDING (awaiting go-ahead)

Next: document library with upload/drag-drop and queue states, chat UI with scope
selector, SSE consumption, clickable citations/source panel, history, feedback,
settings model status, Playwright end-to-end demo.
