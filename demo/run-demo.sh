#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME="$ROOT/demo/.runtime"
LOGS="$RUNTIME/logs"
PG_NAME="documind-local-demo-pg15"
DB_PORT="${DEMO_DATABASE_PORT:-55432}"
OLLAMA_URL="http://127.0.0.1:11434"
OLLAMA_MODEL="qwen2.5:1.5b"

mkdir -p "$RUNTIME" "$LOGS" "$ROOT/demo/local-data/postgres" "$ROOT/demo/local-data/uploads"

fail_if_listening() {
  local port="$1"
  if python3 -c 'import socket,sys; s=socket.socket(); s.settimeout(.2); rc=s.connect_ex(("127.0.0.1", int(sys.argv[1]))); s.close(); sys.exit(0 if rc == 0 else 1)' "$port"; then
    echo "Port $port is already in use; refusing to replace an existing service." >&2
    exit 1
  fi
}

for port in "$DB_PORT" 8000 5173; do
  fail_if_listening "$port"
done

if [[ ! -x "$ROOT/backend/.venv/bin/python" ]]; then
  echo "Backend virtual environment not found. Run: cd backend && uv sync --extra local-models --group test" >&2
  exit 1
fi
if [[ ! -x "$ROOT/frontend/node_modules/.bin/vite" ]]; then
  echo "Frontend dependencies not found. Run: cd frontend && npm install" >&2
  exit 1
fi
(
  cd "$ROOT/backend"
  .venv/bin/python "$ROOT/demo/create_sample_documents.py"
)
if ! command -v ollama >/dev/null 2>&1; then
  echo "Ollama is not installed. Install Ollama, then rerun this script." >&2
  exit 1
fi

if [[ ! -f "$RUNTIME/db-password" ]]; then
  umask 077
  python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$RUNTIME/db-password"
fi
DB_PASSWORD="$(<"$RUNTIME/db-password")"
DATABASE_URL="postgresql+psycopg://documind:${DB_PASSWORD}@127.0.0.1:${DB_PORT}/documind_demo"

container_exists=false
if docker container inspect "$PG_NAME" >/dev/null 2>&1; then
  label="$(docker inspect -f '{{ index .Config.Labels "documind.local-demo" }}' "$PG_NAME")"
  if [[ "$label" != "true" ]]; then
    echo "Container name $PG_NAME is already used by an unrelated container; refusing to touch it." >&2
    exit 1
  fi
  container_exists=true
fi

if [[ "$container_exists" == false ]]; then
  docker run -d \
    --name "$PG_NAME" \
    --label documind.local-demo=true \
    --restart no \
    -p "127.0.0.1:${DB_PORT}:5432" \
    -e POSTGRES_USER=documind \
    -e POSTGRES_PASSWORD="$DB_PASSWORD" \
    -e POSTGRES_DB=documind_demo \
    -v "$ROOT/demo/local-data/postgres:/var/lib/postgresql/data" \
    pgvector/pgvector:pg15 >/dev/null
else
  running="$(docker inspect -f '{{.State.Running}}' "$PG_NAME")"
  if [[ "$running" != "true" ]]; then
    docker start "$PG_NAME" >/dev/null
  fi
fi

ready=false
for _ in $(seq 1 60); do
  if docker exec "$PG_NAME" pg_isready -U documind -d documind_demo >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done
if [[ "$ready" != true ]]; then
  echo "PostgreSQL did not become ready; inspect Docker container $PG_NAME." >&2
  exit 1
fi

ollama_started=false
if ! curl --silent --fail "$OLLAMA_URL/api/tags" >/dev/null; then
  fail_if_listening 11434
  (
    export OLLAMA_HOST=127.0.0.1:11434
    exec ollama serve
  ) >"$LOGS/ollama.log" 2>&1 &
  printf '%s\n' "$!" > "$RUNTIME/ollama.pid"
  ollama_started=true
  ready=false
  for _ in $(seq 1 60); do
    if curl --silent --fail "$OLLAMA_URL/api/tags" >/dev/null; then
      ready=true
      break
    fi
    sleep 1
  done
  if [[ "$ready" != true ]]; then
    echo "Ollama did not become ready; inspect $LOGS/ollama.log." >&2
    exit 1
  fi
fi

if ! ollama list | awk 'NR > 1 {print $1}' | grep -Fxq "$OLLAMA_MODEL"; then
  echo "Downloading the approved local model $OLLAMA_MODEL ..."
  ollama pull "$OLLAMA_MODEL"
fi

export DATABASE_URL
export UPLOAD_STORAGE_PATH="$ROOT/demo/local-data/uploads"
export EMBEDDING_MODEL="sentence-transformers/all-MiniLM-L6-v2"
export EMBEDDING_DIMENSIONS=384
export EMBEDDING_DEVICE=cpu
export EMBEDDING_BATCH_SIZE=4
export MODEL_LOCAL_FILES_ONLY=false
export LLM_BASE_URL="$OLLAMA_URL/v1"
export LLM_MODEL="$OLLAMA_MODEL"
export LLM_TIMEOUT_SECONDS=120
export VITE_API_BASE_URL=http://127.0.0.1:8000
export RERANKER_ENABLED=false
export REDIS_URL=""
export OTEL_ENABLED=false

(
  cd "$ROOT/backend"
  uv run python -c 'from sentence_transformers import SentenceTransformer; m=SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2"); v=m.encode(["DocuMind local embedding readiness check"], normalize_embeddings=True); print(f"MiniLM ready: dimensions={v.shape[1]}")'
)

export MODEL_LOCAL_FILES_ONLY=true
(
  cd "$ROOT/backend"
  uv run alembic upgrade head
  uv run python -m app.db.provision
)

(
  cd "$ROOT/backend"
  exec uv run python -m app.worker
) >"$LOGS/worker.log" 2>&1 &
printf '%s\n' "$!" > "$RUNTIME/worker.pid"

(
  cd "$ROOT/backend"
  exec uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
) >"$LOGS/api.log" 2>&1 &
printf '%s\n' "$!" > "$RUNTIME/api.pid"

ready=false
for _ in $(seq 1 90); do
  if curl --silent --fail http://127.0.0.1:8000/health/ready >/dev/null; then
    ready=true
    break
  fi
  sleep 1
done
if [[ "$ready" != true ]]; then
  echo "API did not become ready; inspect $LOGS/api.log." >&2
  exit 1
fi

(
  cd "$ROOT/frontend"
  exec ./node_modules/.bin/vite --host 127.0.0.1 --port 5173 --strictPort
) >"$LOGS/frontend.log" 2>&1 &
printf '%s\n' "$!" > "$RUNTIME/frontend.pid"

ready=false
for _ in $(seq 1 60); do
  if curl --silent --fail http://127.0.0.1:5173/ >/dev/null; then
    ready=true
    break
  fi
  sleep 1
done
if [[ "$ready" != true ]]; then
  echo "Frontend did not become ready; inspect $LOGS/frontend.log." >&2
  exit 1
fi

if [[ "$ollama_started" == true ]]; then
  : > "$RUNTIME/ollama-started-by-demo"
fi

cat <<EOF
DocuMind local demo is running.
  Frontend: http://127.0.0.1:5173
  API:      http://127.0.0.1:8000
  Health:   http://127.0.0.1:8000/health/ready
  Logs:     $LOGS/
Stop the demo with: ./demo/stop-demo.sh
The database container and ignored local data are preserved on stop.
EOF
