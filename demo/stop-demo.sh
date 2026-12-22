#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME="$ROOT/demo/.runtime"
PG_NAME="documind-local-demo-pg15"

stop_recorded_process() {
  local name="$1"
  local expected="$2"
  local pid_file="$RUNTIME/$name.pid"
  [[ -f "$pid_file" ]] || return 0
  local pid
  pid="$(<"$pid_file")"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    local command
    command="$(ps -p "$pid" -o command= 2>/dev/null || true)"
    if [[ "$command" == *"$expected"* ]]; then
      kill -TERM "$pid"
      echo "Stopped $name (pid $pid)."
    else
      echo "Skipped pid $pid for $name; it no longer matches the expected command." >&2
    fi
  fi
  rm -f "$pid_file"
}

stop_recorded_process frontend "node_modules/.bin/vite"
stop_recorded_process api "uvicorn app.main:app"
stop_recorded_process worker "app.worker"

if [[ -f "$RUNTIME/ollama-started-by-demo" ]]; then
  stop_recorded_process ollama "ollama serve"
  rm -f "$RUNTIME/ollama-started-by-demo"
fi

if docker container inspect "$PG_NAME" >/dev/null 2>&1; then
  label="$(docker inspect -f '{{ index .Config.Labels "documind.local-demo" }}' "$PG_NAME")"
  if [[ "$label" == "true" ]] && [[ "$(docker inspect -f '{{.State.Running}}' "$PG_NAME")" == "true" ]]; then
    docker stop "$PG_NAME" >/dev/null
    echo "Stopped demo PostgreSQL container; data was preserved."
  fi
fi
