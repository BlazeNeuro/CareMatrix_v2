#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

START_FULL=false
SMOKE_ONLY=false

for arg in "$@"; do
  case "$arg" in
    --full)
      START_FULL=true
      ;;
    --smoke)
      SMOKE_ONLY=true
      ;;
    -h|--help)
      cat <<'EOF'
Usage: ./start.sh [--full] [--smoke]

Starts MediLink (CareMatrix_v2):
  1. Docker infrastructure: PostgreSQL + PostGIS (5433) and Redis (6379)
     With --full: also starts Keycloak (8080), LocalStack S3/KMS (4566), and 4-node Besu (8545)
  2. Environment setup (backend/.env, frontend/.env.local)
  3. Alembic migrations + idempotent Delhi-NCR hospital seed
  4. Neon Object Storage connectivity check (when .env.local exists)
  5. FastAPI backend (8000), Celery worker & beat, and Next.js frontend (3000)

Options:
  --full    Also start Keycloak, LocalStack, and Hyperledger Besu containers
  --smoke   Boot everything, verify health/UI endpoints, then exit cleanly
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg (use --help for usage)" >&2
      exit 1
      ;;
  esac
done

PIDS=()

kill_tree() {
  local pid="$1"
  local child
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    kill_tree "$child"
  done
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
  fi
}

cleanup() {
  local exit_code=$?
  trap - INT TERM EXIT
  if [ ${#PIDS[@]} -gt 0 ]; then
    echo ""
    echo "Stopping MediLink application processes..."
    for pid in "${PIDS[@]}"; do
      kill_tree "$pid"
    done
    wait "${PIDS[@]}" 2>/dev/null || true
  fi
  exit "$exit_code"
}
trap cleanup INT TERM EXIT

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "Error: '$1' is required but not installed or not in PATH." >&2
    exit 1
  fi
}

echo "==> Checking prerequisites..."
require_cmd docker
require_cmd python3
require_cmd node
require_cmd npm
require_cmd curl

for port in 8000 3000; do
  if ss -tln 2>/dev/null | grep -qE ":${port}\b"; then
    echo "Error: port $port is already in use. Stop the existing process before running start.sh." >&2
    exit 1
  fi
done

echo "==> Ensuring environment files..."
if [ ! -f "$BACKEND_DIR/.env" ]; then
  cp "$ROOT_DIR/.env.example" "$BACKEND_DIR/.env"
  echo "   Created backend/.env from .env.example"
fi

if [ ! -f "$FRONTEND_DIR/.env.local" ]; then
  cp "$FRONTEND_DIR/.env.example" "$FRONTEND_DIR/.env.local"
  echo "   Created frontend/.env.local from frontend/.env.example"
else
  if ! grep -q '^NEXT_PUBLIC_API_URL=' "$FRONTEND_DIR/.env.local"; then
    printf '\nNEXT_PUBLIC_API_URL=http://localhost:8000\n' >> "$FRONTEND_DIR/.env.local"
  fi
  if ! grep -q '^NEXT_PUBLIC_WS_URL=' "$FRONTEND_DIR/.env.local"; then
    printf 'NEXT_PUBLIC_WS_URL=ws://localhost:8000\n' >> "$FRONTEND_DIR/.env.local"
  fi
fi

echo "==> Ensuring Python venv and Node dependencies..."
if [ ! -x "$BACKEND_DIR/venv/bin/uvicorn" ]; then
  python3 -m venv "$BACKEND_DIR/venv"
  "$BACKEND_DIR/venv/bin/pip" install --upgrade pip
  "$BACKEND_DIR/venv/bin/pip" install -r "$BACKEND_DIR/requirements.txt"
fi

if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
  (cd "$FRONTEND_DIR" && npm install)
fi

echo "==> Starting Docker infrastructure..."
COMPOSE_SERVICES=(postgres redis)
if [ "$START_FULL" = true ]; then
  COMPOSE_SERVICES+=(keycloak localstack besu-node1 besu-node2 besu-node3 besu-node4)
fi
(cd "$ROOT_DIR" && docker compose up -d "${COMPOSE_SERVICES[@]}")

wait_for_container_healthy() {
  local container="$1"
  local timeout="${2:-90}"
  local elapsed=0
  while [ "$elapsed" -lt "$timeout" ]; do
    local status
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$container" 2>/dev/null || echo "missing")"
    if [ "$status" = "healthy" ] || [ "$status" = "running" ]; then
      if [ "$status" = "healthy" ]; then
        return 0
      fi
    fi
    sleep 2
    elapsed=$((elapsed + 2))
  done
  echo "Error: container '$container' did not become healthy within ${timeout}s." >&2
  exit 1
}

wait_for_container_healthy medilink-postgis 90
wait_for_container_healthy medilink-redis 60
if [ "$START_FULL" = true ]; then
  wait_for_container_healthy medilink-localstack 120
  wait_for_container_healthy medilink-keycloak 120
  wait_for_container_healthy medilink-besu-node1 120
fi
echo "   Infrastructure healthy."

echo "==> Running database migrations & seeding demo hospitals..."
(
  cd "$BACKEND_DIR"
  venv/bin/alembic upgrade head
  venv/bin/python -m app.services.seed
)

if [ -f "$ROOT_DIR/.env.local" ] && [ -f "$ROOT_DIR/test-neon-storage.mjs" ] && [ -d "$ROOT_DIR/node_modules" ]; then
  echo "==> Verifying Neon Object Storage..."
  if ! (cd "$ROOT_DIR" && node --env-file=.env.local test-neon-storage.mjs); then
    echo "   Warning: Neon Object Storage smoke check failed (continuing startup)." >&2
  fi
fi

echo "==> Starting FastAPI backend (http://localhost:8000)..."
(
  cd "$BACKEND_DIR"
  exec venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 --reload
) > "$BACKEND_DIR/uvicorn.log" 2>&1 &
PIDS+=($!)

echo "==> Starting Celery worker & beat..."
(
  cd "$BACKEND_DIR"
  exec venv/bin/celery -A app.workers.celery_app worker --loglevel=info
) > "$BACKEND_DIR/celery-worker.log" 2>&1 &
PIDS+=($!)

(
  cd "$BACKEND_DIR"
  exec venv/bin/celery -A app.workers.celery_app beat --loglevel=info
) > "$BACKEND_DIR/celery-beat.log" 2>&1 &
PIDS+=($!)

echo "==> Starting Next.js frontend (http://localhost:3000)..."
(
  cd "$FRONTEND_DIR"
  exec npm run dev
) > "$FRONTEND_DIR/next-dev.log" 2>&1 &
PIDS+=($!)

wait_for_http() {
  local name="$1"
  local url="$2"
  local log_file="$3"
  local timeout="${4:-90}"
  local elapsed=0
  while [ "$elapsed" -lt "$timeout" ]; do
    if curl -fsS "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
    elapsed=$((elapsed + 2))
  done
  echo "Error: $name failed to respond at $url within ${timeout}s. Last log lines:" >&2
  tail -n 30 "$log_file" >&2 || true
  exit 1
}

wait_for_http "FastAPI Backend" "http://localhost:8000/health" "$BACKEND_DIR/uvicorn.log" 60
wait_for_http "Next.js Frontend" "http://localhost:3000" "$FRONTEND_DIR/next-dev.log" 90

LOCAL_IP="$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$' | grep -v '^127\.' | head -n 1 || true)"

echo ""
echo "============================================================"
echo "  MediLink (CareMatrix_v2) is running!"
echo "============================================================"
echo "  Local Site         : http://localhost:3000"
echo "  Loopback Address   : http://127.0.0.1:3000"
if [ -n "$LOCAL_IP" ]; then
  echo "  Network (LAN) Site : http://${LOCAL_IP}:3000"
fi
echo "  Register Hospital  : http://localhost:3000/register"
echo "  Backend API Docs   : http://localhost:8000/docs"
echo "  Backend Health     : http://localhost:8000/health"
if [ -n "$LOCAL_IP" ]; then
  echo "  Network API Docs   : http://${LOCAL_IP}:8000/docs"
fi
if [ "$START_FULL" = true ]; then
  echo "  Keycloak           : http://localhost:8080"
  echo "  LocalStack S3/KMS  : http://localhost:4566"
  echo "  Besu RPC           : http://localhost:8545"
fi
echo ""
echo "  Logs:"
echo "    $BACKEND_DIR/uvicorn.log"
echo "    $BACKEND_DIR/celery-worker.log"
echo "    $BACKEND_DIR/celery-beat.log"
echo "    $FRONTEND_DIR/next-dev.log"
echo "============================================================"

if [ "$SMOKE_ONLY" = true ]; then
  echo "Smoke check passed. Health response:"
  curl -fsS http://localhost:8000/health
  echo ""
  exit 0
fi

echo "Press Ctrl+C to stop backend, Celery, and frontend processes."
wait
