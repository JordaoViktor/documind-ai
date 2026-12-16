# DocuMind AI — Working Agreement

Read the full specification before large changes. Docs live in `docs/`.

## Commands
- `make bootstrap` — check local tools, report missing ones, create `.env` from `.env.example` if absent.
- `make up` / `make down` — local services (non-destructive).
- `make migrate` / `make seed` — Supabase migrations and synthetic fixtures.
- `make dev` — local API + web dev servers.
- `make lint` / `make typecheck` / `make test` — quality gates.
- `make test-integration` / `make test-e2e` / `make eval` / `make smoke`.

## Conventions
- Python 3.12, `uv`, Ruff, strict mypy. Async I/O in API; CPU-heavy work in workers.
- TypeScript strict, Next.js App Router, pnpm, TanStack Query for server state.
- Conventional Commits, small reviewable changes, tests with behavior changes.
- No secrets in git. `.env.example` has placeholders only.

## Boundaries
- Local-first; no paid services/APIs by default.
- Ask before cloud provisioning, deployments, public pushes, destructive operations.
- Synthetic/licensed fixtures only. Never log document text, prompts, tokens or signed URLs.
- Do not claim production readiness or unverified results.
