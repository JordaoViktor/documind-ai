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

Status: COMPLETE (verified 2026-12-16)

Deliverables:
- Workspace route `/workspaces/[workspaceId]` with responsive two-column layout
  (desktop) and stacked mobile layout.
- Document library: drag/drop and file input upload, unsupported-file error state,
  document list with status badges, automatic refetch backoff while active, selected
  document detail with job state/stage/attempts, retry, delete confirmation, and
  short-lived original-file link.
- Chat: private conversation history/list/create, document scope selector, question
  form with max length, authenticated SSE fetch streaming (status stages, heartbeat
  comments, final-only validated answer, stop/abort), error/loading/empty states,
  answer rendering with clickable inline citations and source chips, source drawer
  with excerpt/page/original-file link, feedback buttons, settings panel showing API
  readiness and local model metadata.
- Typed frontend API client, SSE buffer parser, accessible labels/aria-live/alert
  regions, keyboard focusable controls, confirmation for destructive actions.
- Vitest tests for SSE parsing and citation rendering; Playwright E2E covering
  signup, workspace creation, invalid-upload error, synthetic PDF upload→ready,
  question→answer, citation/source panel, feedback, settings, abstention, and mobile
  no-overflow layout. `make test-e2e` runs the full stack via `scripts/e2e-run.sh`
  (deterministic fake providers by default; `E2E_PROVIDERS=real` uses local models).

Verification:
- `make lint` / `make typecheck` — pass (Ruff, ESLint, mypy strict, tsc).
- Backend: 44 unit + 8 integration + 3 security = 55 passed.
- Frontend Vitest: 5 passed (home, SSE parser, citation rendering).
- `pnpm --filter @documind/web build` — success (routes include workspace page).
- `make test-e2e` — 1 Playwright test passed in ~5s with fake providers; an earlier
  run against real local embeddings + Ollama also completed the answer/citation/
  feedback flow before the final settings assertion was generalized.
- `scripts/smoke_rag.py` real local run remains passing (Phase 3 evidence).

Notes / trade-offs:
- No provisional token streaming in UI (final-only verified answer, status stages).
- Document list polls list/detail/job endpoints with bounded backoff; no global
  state library beyond TanStack Query.
- Settings shows readiness/model metadata only; no privileged keys exposed.

## Phase 5 — Hardening

Status: COMPLETE (verified 2026-12-16)

Deliverables:
- Rate limiting: per-user sliding-window limiter on mutating endpoints (HTTP 429
  `rate_limited`), configurable via `RATE_LIMIT_*`; unit + integration tests.
- Stale lease reconciliation: `private.reconcile_stale_leases` + `workers/reconciler.py`
  (`make reconcile`) requeues/fails expired job leases and releases expired outbox
  publish leases; integration test covers requeue and reclaim.
- Structured JSON logging with request/job IDs (exception type only) and low-cardinality
  Prometheus text metrics at `/metrics` (HTTP/job/event counters).
- RAG evaluation harness `scripts/evaluate.py` (`make eval`, `make eval-fake`) with
  synthetic EN/PT dataset, Recall@k/MRR, citation validity, keyword match, abstention,
  latency p50/p95 and cross-tenant result count; calibrated threshold to 0.79 and
  rejected placeholder answers (`...`).
- Security/quality tests extended (rate limit, observability, reconciler, placeholder
  citations); full-suite coverage measured at 82% with 64 tests.
- Dockerfiles (API/web), `.dockerignore`, pre-commit, Dependabot, CI workflow
  (backend/frontend/integration+E2E/docker jobs), architecture, runbook, evaluation
  and interview-guide docs; README roadmap updated.

Verification:
- `make lint` / `make typecheck` — pass.
- Backend: 51 unit + 10 integration + 3 security = 64 passed; coverage 82%.
- Frontend: 5 Vitest passed; build passed; Playwright E2E passed.
- `make eval-fake` — all metrics 1.0, cross-tenant 0, p50 ~46 ms.
- `make eval` real (e5-small + Ollama qwen3:4b, 5-case synthetic dataset): recall@k
  1.0, MRR 1.0, citation validity 1.0, keyword match 1.0, abstention accuracy 1.0,
  cross-tenant 0, p50 474 ms / p95 4059 ms (see docs/evaluation.md).

Notes / blockers:
- CI workflow validated locally and executed green on GitHub (run 49933226382:
  backend, frontend, integration/security, Playwright E2E and Docker image build all
  success); Docker API/web images also built locally as `documind-api:ci` and
  `documind-web:ci`.
- In-process rate limiter/metrics are single-instance; shared store is future work.
- Real qwen3:8b could not be pulled due disk space; qwen3:4b used locally.

## Phase 6 — Optional cloud scaffold

Status: SCAFFOLDED (verified with Terraform fmt/validate; NOT provisioned)

Deliverables:
- `infra/terraform/aws/`: optional AWS ECS Fargate runtime for API, worker, dispatcher
  and reconciler + ALB + ElastiCache Redis (TLS) + ECR + Secrets Manager + VPC/NAT +
  CloudWatch logs + least-privilege ECS roles. Uses Supabase Cloud for Auth/Postgres/
  Storage (no duplicate RDS); Ollama is external and not provisioned.
- Terraform variables without secret defaults, `terraform.tfvars.example` placeholders,
  `backend.tf.example` remote encrypted state guidance, `.terraform.lock.hcl` pinned,
  cost notes and teardown/guardrails in module README.
- `docs/runbooks/cloud-deploy.md` with guarded steps for Supabase Cloud, AWS plan/apply
  approval, ML image build (`INSTALL_ML=true` build arg), and Vercel preview guardrails
  (public env only, exact CORS origin, separate staging data, deployment protection).
- ADR 0005 cloud architecture; CI job added for Terraform fmt/init -backend=false/
  validate without AWS credentials.
- Dockerfile supports optional ML extras via `INSTALL_ML=true` for cloud real
  embeddings; default CI image remains lean.

Verification:
- Terraform 1.17.3: `terraform fmt -check -recursive`, `terraform init -backend=false`,
  `terraform validate` — success (no apply/plan against any cloud account).
- Docker API image rebuilt with build-arg support — success; web image build verified.
- Backend Ruff/mypy/unit tests — pass after adding `dev`/`staging` env values.

Notes / blockers:
- Nothing was provisioned; no AWS/Vercel/Supabase Cloud account was touched and no
  cloud credentials were used. Applying requires explicit approval, accounts and cost
  awareness (baseline non-zero due NAT/ALB/Fargate/Redis).
- ALB TLS/ACM, private ingress, shared Redis auth token, dedicated DB login roles and
  remote state hardening remain pre-production items documented in the runbook.


## Phase 7 — Optional evolution improvements

Status: COMPLETE (verified 2026-12-16)

Deliverables:
- OCR for scanned PDFs: optional `ocr` extra (`pypdfium2`/`pytesseract`/`pillow`)
  plus `tesseract` binary; `OCR_ENABLED`/`OCR_LANGUAGE` settings; scanned fixture
  `scanned_leave_en.pdf`; graceful `scan_only_pdf` fallback if unavailable; unit test.
- Hybrid search/reranking: `match_document_chunks_hybrid` combines vector cosine with
  bounded lexical `ts_rank_cd` boost (`HYBRID_SEARCH_ENABLED`,
  `HYBRID_LEXICAL_WEIGHT=0.15`) under the same membership/scope/ready checks; fake and
  real integration coverage; randomized lexical ranking test.
- Provisional token streaming: Ollama JSON streaming + `delta` SSE events (reset on
  repair, clearly marked provisional in UI); only validated `final` is persisted and
  authoritative; `PROVISIONAL_STREAM_ENABLED`; fake provider stream + unit tests.
- Least-privilege worker/dispatcher DB roles: `documind_worker` and
  `documind_dispatcher` NOLOGIN roles with only RPC execute grants (no table access);
  dispatcher moved to outbox RPCs; workers `SET ROLE` after connecting; security tests
  prove direct table reads are denied.
- Shared Redis rate limit/metrics: `RATE_LIMIT_BACKEND=redis` and
  `METRICS_BACKEND=redis` (Lua sliding window + Redis hash counters) with memory
  fallback; integration tests prove cross-instance sharing; default remains memory.
- Expanded evaluation dataset v1.1: 11 cases / 6 EN+PT documents (remote work, IT
  policy, legacy scoped leave) with document scope support; fake threshold 0.32;
  docs/evaluation updated.

Verification:
- Backend: 55 unit + 15 integration + 3 security = **73 passed**; coverage **81%**.
- Frontend: 5 Vitest; build; Playwright E2E fake passed (~5s) and real providers
  (e5-small + Ollama qwen3:4b) passed (~17.9s) with provisional streaming/hybrid.
- `make eval-fake` (11 cases): all metrics 1.0, cross-tenant 0.
- `make eval` real (11 cases): recall@k 1.0, MRR 1.0, citation validity 1.0, keyword
  match 1.0, abstention accuracy 1.0, cross-tenant 0, p50 563 ms / p95 4937 ms.
- OCR fixture extraction verified locally with tesseract 5.5.5.

Notes:
- OCR language defaults to `eng`; install `tesseract-lang` for other languages.
- Cloud ECS roles use Supabase Cloud login roles; ensure they are members of the
  NOLOGIN least-privilege roles or connect directly as those roles.

## Phase 8 — UI feedback polish

Status: COMPLETE (verified 2026-12-17)

- Added Lucide icons, Spinner/Skeleton primitives, drag/drop upload feedback,
  status badges with active spinners, job progress bar + 4-stage stepper, inline
  delete confirmation, retry/open-source button states, conversation skeletons,
  streaming pipeline stepper, provisional answer with cursor, source panel backdrop,
  empty states, settings readiness cards and auth/workspace loading states.
- Preserved accessible labels/roles and existing E2E selectors.
- Verified: frontend lint/typecheck/5 Vitest/build; Playwright E2E fake (~5s) and real
  providers e5-small + qwen3:4b (~17.6s) passed.

## Phase 9 — Workspace deletion

Status: COMPLETE (verified 2026-12-17)

- Backend: owner-only `DELETE /api/v1/workspaces/{workspace_id}` (204). Migration
  `begin_workspace_deletion` verifies ownership, marks documents deleting, cancels
  pending/running jobs and outbox events, returns storage keys; API deletes stored
  objects via caller-scoped Storage before deleting the workspace row (RLS owner),
  cascading members/documents/versions/chunks/conversations/messages/sources/
  feedback/jobs/outbox. Storage failure returns 502 and leaves deletion retryable.
- UI: delete action in workspace page (confirmation modal) and workspace picker
  cards (inline confirmation), with spinners, errors (403 for non-owners) and
  redirect/refresh of workspace list.
- Tests: owner deletion cleans all tables + storage + blocks worker processing;
  non-member gets 404, member gets 403 and workspace remains; Playwright E2E adds
  owner delete flow (2 E2E tests passing).
- Backend: 75 tests passing; frontend 5 Vitest; lint/typecheck/build pass.
