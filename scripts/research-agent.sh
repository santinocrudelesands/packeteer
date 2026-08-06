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
  "$WORKSPACE/expertise/irfs/IRFS.json"; do
  [[ -e "$required" ]] || {
    echo "Invalid or incomplete workspace for $AGENT: missing $required" >&2
    exit 2
  }
done
shift
cd "$WORKSPACE"
exec pi --print --no-session --name "$AGENT" --no-extensions --no-context-files --no-skills \
  --skill "$WORKSPACE/.pi/skills/irfs" \
  --extension "$WORKSPACE/.pi/extensions/gondolin" \
  --append-system-prompt "$WORKSPACE/.pi/agents/research-system.md" "$@"
