#!/usr/bin/env bash
set -euo pipefail

PACKETEER_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_ROOT="$(cd "$PACKETEER_ROOT/.." && pwd)"
PACKET_DIR="$PROJECT_ROOT/Example_Subagent/expertise/packet"
cd "$PACKET_DIR"
exec pi \
  --print \
  --no-session \
  --name "packeteer" \
  --no-extensions \
  --no-context-files \
  --no-skills \
  --skill "$PACKETEER_ROOT/.pi/skills/packeteer" \
  --extension "$PACKETEER_ROOT/.pi/extensions/gondolin" \
  --append-system-prompt "$PACKETEER_ROOT/.pi/agents/packeteer-system.md" \
  "$@"
