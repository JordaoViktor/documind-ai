# DocuMind AI

**Local-first document intelligence, powered by retrieval-augmented generation (RAG).**

![Status](https://img.shields.io/badge/status-in%20development-orange)
![Python](https://img.shields.io/badge/Python-FastAPI-3776AB?logo=python&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-TypeScript-000000?logo=nextdotjs)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Ollama-333333)
![License](https://img.shields.io/badge/license-MIT-blue)

> **Project status:** Early development. This README describes the intended architecture and roadmap, not a completed or deployed application. Setup instructions and verified results will be added as implementation progresses.

## Overview

DocuMind AI is an open-source engineering project designed to turn document collections into searchable knowledge. Users will be able to upload documents, ask natural-language questions, and receive answers grounded in the original source material, with traceable citations.

The goal is to explore practical AI engineering beyond a simple chatbot: reliable document ingestion, tenant-aware retrieval, asynchronous workloads, reproducible infrastructure, and measurable answer quality. The default development environment is designed to run locally without paid AI APIs.

## Planned capabilities

- Secure workspace authentication, document access and tenant isolation.
- PDF, plain text and Markdown ingestion with processing status and retry support.
- Semantic search using multilingual embeddings and PostgreSQL/pgvector.
- RAG pipelines orchestrated with LangGraph, including evidence checks and source citations.
- Local LLM inference through Ollama, with extensible provider adapters.
- Streaming chat, conversation history and user feedback.
- Background processing with Celery, Redis and durable job state.
- Automated evaluation, integration tests and security regression tests.
- Optional AWS deployment using Terraform; local development does not require cloud resources.

## Technology stack

| Layer | Planned technologies |
| --- | --- |
| API and validation | Python, FastAPI, Pydantic, Uvicorn |
| AI and retrieval | LangGraph, Ollama, Sentence Transformers |
| Persistence | PostgreSQL, pgvector, SQLAlchemy |
| Authentication and storage | Supabase Auth, RLS, private Supabase Storage |
| Background jobs | Celery, Redis, transactional outbox |
| Web application | Next.js, React, TypeScript, Tailwind CSS, shadcn/ui, TanStack Query |
| Quality and testing | Ruff, static type checking, Pytest, Playwright |
| Infrastructure | Docker Compose, Supabase CLI, GitHub Actions, Terraform |
| Optional cloud | AWS ECS/Fargate, S3; Vercel personal preview |

## Target architecture

```mermaid
flowchart LR
    U[User] --> W[Next.js web]
    W --> AUTH[Supabase Auth]
    W -->|Authenticated requests| API[FastAPI]
    API -->|Authorized access| DB[(PostgreSQL + pgvector)]
    API --> STORAGE[(Private object storage)]
    API -->|Job + outbox| DB
    DB --> DISPATCH[Outbox dispatcher]
    DISPATCH --> REDIS[(Redis broker)]
    REDIS --> WORKER[Celery worker]
    WORKER --> STORAGE
    WORKER --> EMB[Sentence Transformers]
    WORKER --> DB
    API --> GRAPH[LangGraph RAG]
    GRAPH --> EMB
    GRAPH -->|Tenant-scoped retrieval| DB
    GRAPH --> LLM[Ollama local LLM]
    GRAPH -->|Answer + verified citations| API
```

### Document ingestion

1. Authenticate the user and validate workspace membership and file constraints.
2. Store the document privately and persist an ingestion job.
3. Dispatch the job to a background worker.
4. Extract text, preserve page metadata, split into chunks and generate embeddings.
5. Index chunks in pgvector and update the persistent processing status.

### Question answering

1. Validate the user's access to the selected workspace and documents.
2. Embed the question and retrieve relevant authorized passages.
3. Construct a bounded context and generate a grounded answer.
4. Validate source references and return citations, or report insufficient evidence.

## Engineering principles

- **Pragmatic modular architecture:** separate domain rules, application use cases, infrastructure adapters and HTTP interfaces without premature microservices.
- **Security by design:** server-side authorization, RLS, private storage, input limits, secret management and adversarial document tests.
- **Reliable processing:** idempotent jobs, bounded retries, durable state and recovery from worker failures.
- **Grounded AI:** treat retrieved documents as untrusted data, constrain model behavior, validate citations and measure retrieval quality.
- **Local-first:** keep inference and embeddings local by default; commercial providers and cloud deployment are optional.
- **Reproducibility:** pinned dependencies, migrations, synthetic fixtures, documented decisions and automated quality checks.

## Proposed repository structure

```text
documind-ai/
├── apps/
│   ├── api/                # FastAPI, RAG, domain and background workers
│   └── web/                # Next.js application
├── supabase/               # Local configuration, migrations and RLS tests
├── infra/
│   ├── compose.yaml        # Local services
│   └── terraform/aws/      # Optional cloud infrastructure
├── fixtures/synthetic/     # Safe demonstration documents
├── scripts/                # Bootstrap, smoke tests and evaluation
├── docs/                   # Architecture, ADRs and operational runbooks
└── .github/workflows/       # Continuous integration
```

## Development roadmap

- [x] Phase 0 — Repository foundation, architecture decisions and local tooling
- [x] Phase 1 — Authentication, workspace authorization and persistence
- [x] Phase 2 — Document upload, storage and asynchronous ingestion
- [x] Phase 3 — Embeddings, semantic retrieval and LangGraph RAG
- [x] Phase 4 — Web dashboard, streaming chat and source references
- [x] Phase 5 — Security, automated evaluations, observability and CI
- [x] Phase 6 — Optional AWS Terraform scaffold and Vercel deployment guardrails (nothing provisioned)

Phase 6 is **study-only**: no Terraform apply/deploy job, no cloud credentials in CI, and no Vercel/AWS resources are created. CI runs only local validation and Docker builds.

## Getting started

The runnable application is not available yet. To follow development, clone the repository:

```bash
git clone https://github.com/JordaoViktor/documind-ai.git
cd documind-ai
```

The intended local development environment will use Python with uv, Node.js with pnpm, Docker, Supabase CLI and host-native Ollama. Exact prerequisites, locked versions, bootstrap commands and demonstration instructions will be documented when the first working vertical slice is available.

## Quality strategy

The planned test suite covers domain behavior, API contracts, database and worker integration, cross-tenant access denial, upload validation, prompt injection resistance and end-to-end user journeys. RAG evaluations will use synthetic or appropriately licensed documents and report actual retrieval and citation metrics. No coverage, performance or deployment claims are made before verification.

## Privacy and cost

Local inference is the default. Documents should remain in the configured environment; hosted providers require explicit configuration. Use synthetic or licensed documents for public demonstrations, and never commit credentials or private data.

The local development path is intended to require no paid services, excluding hardware and electricity. Optional cloud infrastructure and commercial AI APIs may incur charges and are not required for the MVP.

## License

Released under the [MIT License](LICENSE). Third-party models and dependencies retain their respective licenses.

## Author

[Jordão Victor Pinheiro](https://github.com/JordaoViktor) — Software Engineer.

