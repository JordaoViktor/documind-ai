# DocuMind AI — Implementation Plan

Source of truth: the owner's specification. This plan translates it into ordered,
verifiable phases. Do not mark a phase complete until its exit gate has actually run.

## Phase 0 — Inspect + foundation

Deliverables:
- Monorepo layout, `docs/`, ADRs, progress log, short `CLAUDE.md`.
- Python project (`apps/api`) with strict typing and lint config, locked with `uv`.
- Next.js project (`apps/web`) with strict TypeScript, locked with `pnpm`.
- `.env.example` with placeholders only, bootstrap script, Makefile targets.
- Local toolchain inspection recorded in `docs/progress.md`.

Exit gate: toolchain/version check recorded; clean backend lint + format + typecheck;
clean frontend lint + typecheck + build/unit baseline; no secrets committed.

Known local blockers at start:
- Docker daemon not running (Docker Desktop installed, not started).
- `ollama` and `terraform` not installed.

## Phase 1 — Auth + persistence

Deliverables: Supabase SQL migrations (schemas, tables, constraints, RLS, vector RPC),
workspace API + membership roles, Supabase SSR login/signup, private storage policies.

Exit gate: real two-user isolation tests and login flow pass against local Supabase.

## Phase 2 — Ingestion

Deliverables: upload validation, private storage, transactional outbox, Redis + Celery,
dispatcher, parsing (PDF/TXT/MD), chunking, local embeddings, status/retry/delete.

Exit gate: synthetic PDF reaches `ready`; duplicate delivery, worker failure and
deletion-while-processing are safe.

## Phase 3 — RAG

Deliverables: authorized retrieval RPC, LangGraph query graph, Ollama adapter,
citation validation, abstention, structured final answer.

Exit gate: real local question answered with correct page citation; unanswerable case
abstains.

## Phase 4 — Product UI

Deliverables: library, chat with SSE progress, source panel, history, feedback, settings.

Exit gate: Playwright end-to-end demo; mobile layout and error states verified.

## Phase 5 — Hardening

Deliverables: rate limiting, security suite, evaluation harness, structured logs,
metrics, CI workflow, docs (security, architecture, interview guide).

Exit gate: all implemented gates pass or real blockers are documented.

## Phase 6 — Optional cloud

Only with explicit approval. Terraform validation, cost notes, optional Vercel preview.
No provisioning by default.
