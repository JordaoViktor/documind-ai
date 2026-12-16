# Security Model (living document)

## Scope
Local-first reference implementation. No cloud deployment or paid providers by default.
This document tracks the threat model and controls; phases are noted.

## Trust boundaries
- Browser holds only Supabase publishable key and short-lived user session.
- FastAPI verifies JWT signature, issuer, audience, expiry and required claims.
  HS256 is accepted only when a local symmetric secret is explicitly configured;
  asymmetric tokens are verified through JWKS. Browser role claims are never trusted.
- User-facing database and Storage operations run with the caller JWT so RLS and
  Storage policies are enforced.
- Server-only credentials (service role, worker DB credentials) must never reach the
  browser or user-facing API responses.

## Threat model and current controls

| Threat | Control | Status |
|---|---|---|
| Cross-tenant IDOR | Composite FKs, workspace membership helpers, RLS on all public tables, two-user tests | Phase 1 implemented/tested |
| RLS bypass | Private schema not exposed; helper functions security definer with pinned search_path; explicit grants; anon revoked | Phase 1 implemented/tested |
| Storage leakage | Private bucket, path pattern `<workspace>/<document>/<version>/original.<ext>`, policies validate membership and document record/uploader; download test with second user | Phase 1 implemented/tested |
| Forged/expired JWT, wrong issuer/audience | TokenVerifier with signature, issuer, audience, exp checks; algorithm allowlist | Phase 1 implemented/tested |
| Role escalation | Only owner can mutate memberships; members cannot add themselves to a workspace | Phase 1 implemented/tested |
| Conversation privacy | Owner-only policies; second user cannot read conversation/messages | Phase 1 implemented/tested |
| Malicious upload / path traversal | Extension + magic-byte validation, 20 MiB cap, 200-page cap, UTF-8 check, encrypted/scan-only/invalid rejection, server-generated IDs, sanitized titles, bounded temp files, private caller-scoped Storage upload | Phase 2 implemented/tested |
| Prompt injection in documents | Read-only RAG graph, delimited/escaped untrusted evidence, no tools/network actions, structured answer validation, server-assembled citations, bounded context/retries | Phase 3 implemented/tested |
| SSRF | Ollama base URL, model name and worker/dispatcher URLs are server configuration only; retrieval is workspace-scoped RPC | Phase 3 implemented |
| Denial of service | Upload size/page/extraction bounds, worker leases/time limits, bounded batch embeddings, bounded retrieval top_k/context/output, single in-process inference semaphore; per-user rate limits pending Phase 5 | Phase 2/3 partial |
| Secret leakage | SecretStr settings, `.env` ignored, no token logging, security tests for error shape | Phase 0/1 baseline; expand Phase 5 |
| Deletion races | `deleting` state first, jobs/outbox cancelled, Storage removed, doc row cascade, worker completion checks lease/state and never reactivates deleted docs | Phase 2 implemented/tested |

## Known limitations (Phase 1)
- Login UI has been built and typechecked; full browser E2E login flow is scheduled
  with Playwright in Phase 4. Backend auth sign-in and token validation are tested.
- Invitation flow and last-owner protection are not implemented yet.
- Local Supabase binds services broadly by default; local only, never expose publicly.
- Retrieval RPC checks membership, requested document IDs, ready status and active
  versions; chunk access is re-verified before persisting final citations.
- Prompt injection is mitigated by treating retrieved text as escaped untrusted data
  and constraining the LLM to structured JSON with citation validation; it is not
  claimed to be completely unsolvable. Grounding quality is evaluated separately.
- Worker/dispatcher connect with the local Postgres URL and call only narrow
  `private.*` security-definer RPCs (leases, retries, atomic completion). Separate
  least-privilege login roles are a Phase 5 hardening item; Storage service-role key
  is used only inside worker code with DB-derived object keys.
- Redis has no password in local Compose and binds to loopback only; add auth for any
  non-local setup.
