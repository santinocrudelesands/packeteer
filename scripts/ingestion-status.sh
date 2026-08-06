#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
QUEUE_OVERRIDE="${INGESTION_QUEUE_FILE:-}"
if [[ -f "$ROOT/Memory_Foundry/.env" ]]; then
  set -a
  . "$ROOT/Memory_Foundry/.env"
  set +a
fi
[[ -z "$QUEUE_OVERRIDE" ]] || export INGESTION_QUEUE_FILE="$QUEUE_OVERRIDE"
PYTHON="$ROOT/Memory_Foundry/.venv/bin/python3"
[[ -x "$PYTHON" ]] || PYTHON=python3
exec "$PYTHON" "$ROOT/Memory_Foundry/watcher.py" --status
