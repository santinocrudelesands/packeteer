#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENT="${1:-}"
[[ "$AGENT" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || {
  echo "Invalid agent name: $AGENT" >&2
  exit 2
}
TEMPLATE="$ROOT/example_subagents/$AGENT"
for required in \
  "$TEMPLATE/.pi/agents/research-system.md" \
  "$TEMPLATE/.pi/extensions/gondolin" \
  "$TEMPLATE/.pi/skills/irfs" \
  "$TEMPLATE/expertise/irfs/outbox" \
  "$TEMPLATE/expertise/irfs/processed" \
  "$TEMPLATE/expertise/irfs/rejected" \
  "$TEMPLATE/expertise/packet/packet.json" \
  "$TEMPLATE/expertise/packet/packet-index.json"; do
  [[ -e "$required" ]] || {
    echo "Invalid or incomplete workspace for $AGENT: missing $required" >&2
    exit 2
  }
done
shift

# Every session runs from a disposable copy. Its directory structure preserves
# the Gondolin extension's existing ../.. /database/<agent> output resolution.
mkdir -p "$ROOT/.runtime"
RUN_ROOT="$(mktemp -d "$ROOT/.runtime/research-agent.${AGENT}.XXXXXXXX")"
WORKSPACE="$RUN_ROOT/example_subagents/$AGENT"
STAGED_OUTPUT="$RUN_ROOT/database/$AGENT"
PERSISTENT_OUTPUT="$ROOT/database/$AGENT/$(basename "$RUN_ROOT")"
CANONICAL_OUTBOX="$TEMPLATE/expertise/irfs/outbox"

cleanup() {
  rm -rf "$RUN_ROOT"
}
trap cleanup EXIT INT TERM

# Do not carry prior IRFS events or host-generated archive/rejection files into
# the session. The agent sees empty directories and can create only new events.
mkdir -p "$WORKSPACE" "$STAGED_OUTPUT"
rsync -a \
  --exclude='.venv/' \
  --exclude='__pycache__/' \
  --exclude='*.pyc' \
  --exclude='.DS_Store' \
  --exclude='expertise/irfs/outbox/***' \
  --exclude='expertise/irfs/processed/***' \
  --exclude='expertise/irfs/rejected/***' \
  "$TEMPLATE/" "$WORKSPACE/"
mkdir -p \
  "$WORKSPACE/expertise/irfs/outbox" \
  "$WORKSPACE/expertise/irfs/processed" \
  "$WORKSPACE/expertise/irfs/rejected"

# Load the required Gondolin extension plus any optional extensions installed
# in this run's copied workspace. This keeps agent discovery filesystem-driven.
extensions=(--extension "$WORKSPACE/.pi/extensions/gondolin")
for extension in "$WORKSPACE/.pi/extensions"/*; do
  [[ -d "$extension" && "$(basename "$extension")" != "gondolin" ]] || continue
  extensions+=(--extension "$extension")
done

set +e
(
  cd "$WORKSPACE"
  pi --print --mode "${PI_MODE:-text}" --no-session --name "$AGENT" --no-extensions --no-context-files --no-skills \
    --skill "$WORKSPACE/.pi/skills/irfs" \
    "${extensions[@]}" \
    --append-system-prompt "$WORKSPACE/.pi/agents/research-system.md" "$@"
)
agent_status=$?
set -e

# Hand off only newly finalized IRFS events to the existing, watcher-owned
# outbox. A hidden temporary destination prevents the watcher seeing a partial
# copy. Invalid events remain the watcher's responsibility to reject.
handoff_failed=0
while IFS= read -r -d '' event; do
  filename="$(basename "$event")"
  if [[ ! "$filename" =~ ^[0-9a-fA-F-]{36}\.json$ ]]; then
    echo "Ignoring invalid IRFS event filename: $filename" >&2
    handoff_failed=1
    continue
  fi
  destination="$CANONICAL_OUTBOX/$filename"
  if [[ -e "$destination" ]]; then
    echo "Refusing to overwrite existing IRFS event: $destination" >&2
    handoff_failed=1
    continue
  fi
  temporary="$CANONICAL_OUTBOX/.${filename}.tmp"
  cp "$event" "$temporary" && mv "$temporary" "$destination" || {
    rm -f "$temporary"
    echo "Could not hand off IRFS event: $filename" >&2
    handoff_failed=1
  }
done < <(find "$WORKSPACE/expertise/irfs/outbox" -maxdepth 1 -type f -name '*.json' -print0)

# Requested research deliverables are retained even when the agent reports a
# failure, so partial output is available for review. Everything else remains
# under RUN_ROOT and is deleted by the EXIT trap.
mkdir -p "$PERSISTENT_OUTPUT"
rsync -a "$STAGED_OUTPUT/" "$PERSISTENT_OUTPUT/"

if [[ "$handoff_failed" -ne 0 ]]; then
  exit 1
fi
exit "$agent_status"
