# ADR 0001 — Modular monolith with layered Python application

Status: accepted

Context: The project needs clear separation between domain rules, use cases,
external adapters and HTTP transport without microservice overhead.

Decision: Single Python package `documind` with `domain`, `application`,
`infrastructure`, `api`, `rag`, `workers`. API and Celery worker share the same
application package. External systems are reached through small typed protocols.

Consequences: Easy local development and shared types. Boundaries are enforced by
convention and review, not network calls. Heavy dependencies (ML) are optional
extras so the core API can be installed and tested quickly.
