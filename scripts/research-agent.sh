#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENT="${1:-}"
[[ "$AGENT" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || {
  echo "Invalid agent name: $AGENT" >&2
  exit 2
}
WORKSPACE="$ROOT/example_subagents/$AGENT"
for required in \
  "$WORKSPACE/.pi/agents/research-system.md" \
  "$WORKSPACE/.pi/extensions/gondolin" \
  "$WORKSPACE/.pi/skills/irfs" \
  "$WORKSPACE/expertise/irfs/outbox" \
  "$WORKSPACE/expertise/irfs/processed" \
  "$WORKSPACE/expertise/irfs/rejected" \
  "$WORKSPACE/expertise/packet/packet.json" \
  "$WORKSPACE/expertise/packet/packet-index.json"; do
  [[ -e "$required" ]] || {
    echo "Invalid or incomplete workspace for $AGENT: missing $required" >&2
    exit 2
  }
done
shift
cd "$WORKSPACE"

# Load the required Gondolin extension plus any optional extensions installed
# in this agent workspace. This keeps agent discovery filesystem-driven.
extensions=(--extension "$WORKSPACE/.pi/extensions/gondolin")
for extension in "$WORKSPACE/.pi/extensions"/*; do
  [[ -d "$extension" && "$(basename "$extension")" != "gondolin" ]] || continue
  extensions+=(--extension "$extension")
done

exec pi --print --mode "${PI_MODE:-text}" --no-session --name "$AGENT" --no-extensions --no-context-files --no-skills \
  --skill "$WORKSPACE/.pi/skills/irfs" \
  "${extensions[@]}" \
  --append-system-prompt "$WORKSPACE/.pi/agents/research-system.md" "$@"
