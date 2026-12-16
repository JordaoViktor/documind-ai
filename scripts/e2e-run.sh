#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ ! -f .env ]; then
  echo ".env not found; run make bootstrap" >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

# Deterministic fake inference by default for CI speed; E2E_PROVIDERS=real uses .env models.
E2E_PROVIDERS="${E2E_PROVIDERS:-fake}"
if [ "$E2E_PROVIDERS" = "fake" ]; then
  export EMBEDDING_PROVIDER=fake
  export LLM_PROVIDER=fake
  export RETRIEVAL_MIN_SIMILARITY=0.15
fi

if ! python3 - <<'PY'
import socket, sys
busy = False
for port in (8000, 3000):
    sock = socket.socket()
    sock.settimeout(0.5)
    try:
        sock.connect(("127.0.0.1", port))
        busy = True
    except OSError:
        pass
    finally:
        sock.close()
sys.exit(1 if busy else 0)
PY
then
  echo "Ports 8000/3000 are in use. Stop existing dev servers before E2E." >&2
  exit 1
fi
if ! curl -sf http://127.0.0.1:54321/auth/v1/health >/dev/null; then
  echo "Supabase local is not reachable. Run supabase start." >&2
  exit 1
fi

pids=()
cleanup() {
  for pid in "${pids[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT

pnpm --filter @documind/web build >/tmp/documind-e2e-web-build.log 2>&1

uv run --directory apps/api uvicorn documind.main:app --host 127.0.0.1 --port 8000 >/tmp/documind-e2e-api.log 2>&1 &
pids+=("$!")
pnpm --filter @documind/web start >/tmp/documind-e2e-web.log 2>&1 &
pids+=("$!")
uv run --directory apps/api python -m documind.workers.dispatcher >/tmp/documind-e2e-dispatcher.log 2>&1 &
pids+=("$!")
uv run --directory apps/api celery -A documind.workers.celery_app worker --pool=solo --concurrency=1 --loglevel=WARNING -Q documind >/tmp/documind-e2e-worker.log 2>&1 &
pids+=("$!")

for _ in $(seq 1 60); do
  if curl -sf http://127.0.0.1:8000/health/live >/dev/null && curl -sf http://127.0.0.1:3000/login >/dev/null; then
    break
  fi
  sleep 1
done
if ! curl -sf http://127.0.0.1:8000/health/live >/dev/null; then
  echo "API did not start" >&2
  exit 1
fi
sleep 3

pnpm --filter @documind/web exec playwright test
