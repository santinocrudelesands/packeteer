#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENT="${1:-}"
[[ "$AGENT" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] && case "$AGENT" in
  commodities-energy|credit-fixed-income|digital-assets|equity-fundamentals|esg-sustainable-investing|foreign-exchange|macro-economics|portfolio-risk|quantitative-strategies|technical-markets) true ;;
  *) false ;;
esac || {
  echo "Unknown agent: $AGENT" >&2
  exit 2
}
WORKSPACE="$ROOT/example_subagents/$AGENT"
[[ -f "$WORKSPACE/expertise/irfs/IRFS.json" ]] || {
  echo "Missing workspace for $AGENT" >&2
  exit 2
}
shift
cd "$WORKSPACE"
exec pi --print --no-session --name "$AGENT" --no-extensions --no-context-files --no-skills \
  --skill "$WORKSPACE/.pi/skills/irfs" \
  --extension "$WORKSPACE/.pi/extensions/gondolin" \
  --append-system-prompt "$WORKSPACE/.pi/agents/research-system.md" "$@"
