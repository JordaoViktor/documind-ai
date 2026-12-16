# ADR 0003 — Durable jobs with transactional outbox and Celery

Status: accepted (implemented in Phase 2)

Decision: PostgreSQL stores canonical document/job state. An outbox row is written
in the same transaction as the job (`public.enqueue_ingestion`). A dispatcher claims
due events with `FOR UPDATE SKIP LOCKED`, publishes only the job UUID to Redis via
Celery, marks the event published or retries with bounded exponential backoff.
Celery workers use `acks_late`, bounded prefetch and soft/hard time limits; claims
are atomic conditional updates with leases/heartbeats. Delivery is at-least-once;
tasks are idempotent and duplicate delivery is discarded if the job is terminal or
actively leased. PostgreSQL is the source of truth, not Redis.

Phase 2 local limitation: worker/dispatcher connect with the local Postgres URL and
call narrowly scoped `private.*` security-definer RPCs. Separate login roles with
minimal grants are a Phase 5 hardening item.
