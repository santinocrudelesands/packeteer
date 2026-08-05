#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SUBAGENT_ROOT="$PROJECT_ROOT/Example_Subagent"
EXT="$SUBAGENT_ROOT/.pi/extensions/gondolin"
INSTRUCTIONS="$(cat "$SUBAGENT_ROOT/.pi/agents/testing-system.md")"

cd "$SUBAGENT_ROOT"
exec pi \
  --print \
  --no-session \
  --name "Packeteer tester" \
  --no-extensions \
  --no-context-files \
  --no-skills \
  --skill "$SUBAGENT_ROOT/.pi/skills/irfs" \
  --extension "$EXT" \
  --append-system-prompt "$INSTRUCTIONS" \
  "$@"
