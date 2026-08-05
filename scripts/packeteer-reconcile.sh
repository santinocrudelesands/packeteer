#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MEMORY_FOUNDRY="$ROOT/Memory_Foundry"
VENV="$MEMORY_FOUNDRY/.venv/bin/python3"

if [[ ! -x "$VENV" ]]; then
  echo "Missing Memory_Foundry virtualenv. Run: cd Memory_Foundry && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi

cd "$MEMORY_FOUNDRY"
set -a
. ./.env
set +a
export IRFS_DIR="$(cd "$ROOT/Example_Subagent/expertise/irfs" && pwd)"
export IRFS_FORWARDED_DIGESTS_FILE="$MEMORY_FOUNDRY/.irfs-forwarded-digests.json"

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

# One command now starts both halves of the pipeline. The watcher writes the
# Graphiti episode; the monitor observes Neo4j and launches Packeteer.
"$VENV" watcher.py &
watcher_pid=$!
sleep 2
"$VENV" packeteer_monitor.py "$@" &
monitor_pid=$!

wait "$monitor_pid"
