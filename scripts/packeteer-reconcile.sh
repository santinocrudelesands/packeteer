#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MEMORY_FOUNDRY="$ROOT/Memory_Foundry"
VENV="$MEMORY_FOUNDRY/.venv/bin/python3"

if [[ ! -x "$VENV" ]]; then
  echo "Missing Memory_Foundry virtualenv. Recreate it on this host and install requirements.txt." >&2
  exit 1
fi

cd "$MEMORY_FOUNDRY"
set -a
. ./.env
set +a
export SUBAGENTS_ROOT="${SUBAGENTS_ROOT:-$ROOT/example_subagents}"
export INGESTION_QUEUE_FILE="${INGESTION_QUEUE_FILE:-$MEMORY_FOUNDRY/.ingestion-queue.sqlite3}"

watcher_pid=""
monitor_pid=""
cleanup() {
  trap - INT TERM EXIT
  [[ -n "$watcher_pid" ]] && kill "$watcher_pid" 2>/dev/null || true
  [[ -n "$monitor_pid" ]] && kill "$monitor_pid" 2>/dev/null || true
  wait "$watcher_pid" 2>/dev/null || true
  wait "$monitor_pid" 2>/dev/null || true
}
trap cleanup INT TERM EXIT

"$VENV" watcher.py & watcher_pid=$!
"$VENV" packeteer_monitor.py "$@" & monitor_pid=$!
while kill -0 "$watcher_pid" 2>/dev/null && kill -0 "$monitor_pid" 2>/dev/null; do
  sleep 1
done
set +e
if ! kill -0 "$watcher_pid" 2>/dev/null; then
  wait "$watcher_pid"
  status=$?
  finished="watcher"
else
  wait "$monitor_pid"
  status=$?
  finished="monitor"
fi
set -e
if [[ "$finished" == "monitor" && " $* " == *" --once "* ]]; then
  exit "$status"
fi
echo "packeteer-reconcile: $finished exited unexpectedly (status $status)" >&2
exit 1
