SHELL := /bin/bash
API_DIR := apps/api
WEB_FILTER := --filter @documind/web
COMPOSE := docker compose -f infra/compose.yaml --env-file .env

.PHONY: bootstrap up down dev migrate seed lint typecheck test test-integration test-security test-e2e eval eval-fake smoke smoke-rag reconcile coverage reset-local api worker dispatcher

bootstrap:
	@bash scripts/bootstrap

up:
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

api:
	uv run --directory $(API_DIR) uvicorn documind.main:app --reload --host 127.0.0.1 --port 8000

worker:
	uv run --directory $(API_DIR) celery -A documind.workers.celery_app worker --pool=solo --concurrency=1 --loglevel=INFO -Q documind

dispatcher:
	uv run --directory $(API_DIR) python -m documind.workers.dispatcher

dev:
	@echo "Run each component in its own terminal:"
	@echo "  make api         # FastAPI on 127.0.0.1:8000"
	@echo "  pnpm $(WEB_FILTER) dev   # Next.js on localhost:3000"
	@echo "  make up          # Redis via Docker Compose"
	@echo "  make worker      # Celery worker"
	@echo "  make dispatcher  # outbox dispatcher"

migrate:
	supabase migration up --local

seed:
	python3 scripts/make_fixtures.py

lint:
	uv run --directory $(API_DIR) ruff check .
	uv run --directory $(API_DIR) ruff format --check .
	pnpm $(WEB_FILTER) lint

typecheck:
	uv run --directory $(API_DIR) mypy src
	pnpm $(WEB_FILTER) typecheck

test:
	uv run --directory $(API_DIR) pytest tests/unit
	pnpm $(WEB_FILTER) test

test-integration:
	uv run --directory $(API_DIR) pytest tests/integration tests/security

test-security:
	uv run --directory $(API_DIR) pytest tests/security

test-e2e:
	bash scripts/e2e-run.sh

eval:
	uv run --directory $(API_DIR) python ../../scripts/evaluate.py

eval-fake:
	EMBEDDING_PROVIDER=fake LLM_PROVIDER=fake RETRIEVAL_MIN_SIMILARITY=0.32 uv run --directory $(API_DIR) python ../../scripts/evaluate.py

smoke:
	uv run --directory $(API_DIR) python ../../scripts/smoke_ingestion.py

smoke-rag:
	uv run --directory $(API_DIR) python ../../scripts/smoke_rag.py

reconcile:
	uv run --directory $(API_DIR) python -m documind.workers.reconciler --once

coverage:
	uv run --directory $(API_DIR) pytest tests/unit tests/integration tests/security --cov=documind --cov-report=term-missing

reset-local:
	@read -r -p "This deletes local Redis volume and resets local Supabase. Type 'reset-local' to continue: " ans; \
	if [ "$$ans" = "reset-local" ]; then \
		bash scripts/reset-local; \
	else echo "aborted"; fi
