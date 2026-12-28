# DocuMind AI

**Local-first document intelligence, powered by retrieval-augmented generation (RAG).**

![Status](https://img.shields.io/badge/status-local%20MVP-green)
![Python](https://img.shields.io/badge/Python-FastAPI-3776AB?logo=python&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-TypeScript-000000?logo=nextdotjs)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Ollama-333333)
![CI](https://img.shields.io/badge/CI-GitHub%20Actions-green)
![License](https://img.shields.io/badge/license-MIT-blue)

## Overview

DocuMind AI turns document collections into searchable knowledge: users upload
documents, ask natural-language questions and receive answers grounded in the original
files with document/page citations. It runs locally without paid AI APIs (Supabase
local, Redis, Ollama, Sentence Transformers).

Implemented: authentication and workspace isolation (RLS), private document storage,
validated async ingestion (Celery/Redis transactional outbox), optional OCR for scoped
PDFs, PostgreSQL/pgvector hybrid retrieval (vector + lexical boost), LangGraph RAG
with citation validation/abstention, SSE chat with provisional token streaming and
validated final answers, feedback, workspace deletion with full cleanup, observability, in-memory/Redis-shared rate limits
and metrics, least-privilege worker/dispatcher DB roles, job reconciliation,
evaluation harness, CI and an optional **study-only** AWS Terraform scaffold.

## Quick start (local, no paid services)

Prerequisites: Docker, Supabase CLI, `uv`, Node.js 24 + pnpm, Python 3.12, and Ollama
for real generation. No AWS, Vercel, Supabase Cloud or AI API account is required.

```bash
make bootstrap            # checks tools, creates .env from .env.example if absent
supabase start            # local Auth/Postgres+pgvector/Storage
make up                   # Redis (loopback; set REDIS_PORT if 6379 is taken)
make migrate              # apply Supabase migrations
make seed                 # generate synthetic fixtures

# in separate terminals:
make api                  # FastAPI on 127.0.0.1:8000
pnpm --filter @documind/web dev   # Next.js on localhost:3000
make dispatcher           # outbox dispatcher
make worker               # Celery ingestion worker
# optional: make reconcile (or run python -m documind.workers.reconciler)

# real local models (one-time downloads, free):
ollama serve && ollama pull qwen3:4b   # or configure qwen3:8b in .env
uv sync --directory apps/api --extra ml
```

Fill local Supabase keys in `.env` (from `supabase status -o env`); `.env` is ignored.
`make bootstrap` creates `.env` and `apps/web/.env.local` from public `NEXT_PUBLIC_*` values
without overwriting existing files. `make up` starts only Redis from `infra/compose.yaml`;
Supabase, the API, dispatcher, worker and web are started by the other commands above.
Deterministic tests/E2E use fake providers (`EMBEDDING_PROVIDER=fake`,
`LLM_PROVIDER=fake`) and need no model downloads.

## Quality and verification

```bash
make lint          # Ruff + ESLint
make typecheck     # mypy strict + tsc
make test          # backend unit + frontend Vitest
make test-integration   # real local Supabase/Redis/Storage integration + security
make test-security # security regression tests only (also included in test-integration)
make test-e2e      # Playwright full-stack flow (fake providers by default)
make eval          # RAG evaluation with configured local providers
make eval-fake     # deterministic RAG evaluation
make coverage      # backend full-suite coverage report
```

Verified locally (2026-12-16, Apple Silicon M4 Pro 48 GB):
- Backend 73 tests passed (55 unit, 15 integration, 3 security), coverage 81%.
- Frontend 5 Vitest tests, build success, 1 Playwright E2E flow passed.
- CI green on GitHub (backend, frontend, integration/security, E2E, Docker builds,
  Terraform validation).
- Real local RAG evaluation (11-case synthetic EN/PT dataset, `multilingual-e5-small`,
  Ollama `qwen3:4b`, hybrid retrieval): recall@k 1.0, MRR 1.0, citation validity 1.0,
  keyword match 1.0, abstention accuracy 1.0, cross-tenant results 0, p50 563 ms /
  p95 4937 ms. Small synthetic sample; details and limitations in
  [`docs/evaluation.md`](docs/evaluation.md).
- More docs: [`docs/architecture.md`](docs/architecture.md),
  [`docs/security.md`](docs/security.md),
  [`docs/runbooks/ingestion.md`](docs/runbooks/ingestion.md),
  [`docs/interview-guide.md`](docs/interview-guide.md).

## Terraform & AWS — optional, study-only

**You do not need an AWS account to study or run this project.** Nothing is
provisioned, no deploy/apply job exists, and CI has no cloud credentials. The
Terraform scaffold in [`infra/terraform/aws/`](infra/terraform/aws/) documents an
optional architecture for study: VPC/NAT, ALB, ECR, ECS Fargate (API, worker,
dispatcher, reconciler), ElastiCache Redis (TLS), Secrets Manager, CloudWatch logs
and least-privilege IAM, with Supabase Cloud remaining the database/auth/storage and
Ollama external.

- Learn locally with `terraform fmt` and `terraform validate` (no account needed);
  CI runs only `fmt`, `init -backend=false` and `validate`.
- Do **not** run `terraform apply` for study: the scaffold uses billable AWS services
  (NAT, ALB, Fargate, ElastiCache). Vercel/Supabase Cloud deployment notes and
  guardrails are also optional in
  [`docs/runbooks/cloud-deploy.md`](docs/runbooks/cloud-deploy.md).
- No Terraform state exists (`terraform state list` reports no state file).

## Roadmap

- [x] Phase 0 — Repository foundation, architecture decisions and local tooling
- [x] Phase 1 — Authentication, workspace authorization and persistence
- [x] Phase 2 — Document upload, storage and asynchronous ingestion
- [x] Phase 3 — Embeddings, semantic retrieval and LangGraph RAG
- [x] Phase 4 — Web dashboard, streaming chat and source references
- [x] Phase 5 — Security, automated evaluations, observability and CI
- [x] Phase 6 — Optional AWS Terraform scaffold and Vercel deployment guardrails
      (study-only; nothing provisioned)

## Privacy and cost

Local inference is the default. Documents remain in the configured environment; no
paid services are required for the local flow (excluding hardware/electricity).
Hosted providers or cloud infrastructure require explicit configuration/approval and
may incur charges. Never commit credentials or private data.

## License

Released under the [MIT License](LICENSE). Third-party models and dependencies retain
their respective licenses.

## Author

[Jordão Victor Pinheiro](https://github.com/JordaoViktor) — Software Engineer.
