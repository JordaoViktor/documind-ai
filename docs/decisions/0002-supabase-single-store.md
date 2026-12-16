# ADR 0002 — Supabase as single PostgreSQL, auth and storage provider

Status: accepted

Decision: Use local Supabase (CLI) for Auth, PostgreSQL + pgvector and private
Storage. A single set of SQL migrations under `supabase/migrations` is the schema
source of truth. No second PostgreSQL instance and no Alembic.

Authorization model:
- User-facing reads/writes and retrieval run with the caller JWT and RLS.
- Workers/dispatcher use narrow least-privilege roles or restricted functions.
- Storage bucket is private; signed URLs only after access checks.

Consequences: Local and hosted environments share migrations. Isolation depends on
correct RLS policies and must be tested with two independent users.
