#!/usr/bin/env bash
set -euo pipefail

PACKETEER_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_ROOT="$(cd "$PACKETEER_ROOT/.." && pwd)"
AGENT="${1:-}"
[[ "$AGENT" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] && case "$AGENT" in
  commodities-energy|credit-fixed-income|digital-assets|equity-fundamentals|esg-sustainable-investing|foreign-exchange|macro-economics|portfolio-risk|quantitative-strategies|technical-markets) true ;;
  *) false ;;
esac || {
  echo "Unknown agent: $AGENT" >&2
  exit 2
}
PACKET_DIR="$PROJECT_ROOT/example_subagents/$AGENT/expertise/packet"
[[ -f "$PACKET_DIR/packet.json" ]] || {
  echo "Usage: $0 <agent-name> [prompt]" >&2
  exit 2
}
shift
cd "$PACKET_DIR"
for key in ${!NEO4J_@}; do unset "$key"; done
exec pi --print --no-session --name "packeteer-$AGENT" --no-extensions --no-context-files --no-skills \
  --skill "$PACKETEER_ROOT/.pi/skills/packeteer" \
  --extension "$PACKETEER_ROOT/.pi/extensions/gondolin" \
  --append-system-prompt "$PACKETEER_ROOT/.pi/agents/packeteer-system.md" "$@"
