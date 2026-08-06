#!/usr/bin/env bash
set -euo pipefail

FOUNDRY="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE="$(cd "$FOUNDRY/../example_subagents" && pwd)"
TARGET="${SUBAGENTS_MOUNT:-/workspace/example_subagents}"

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "Linux bind mounts required; mount each */expertise/irfs/IRFS.json read-only in your container configuration." >&2
  exit 1
fi
if mountpoint -q "$TARGET"; then
  echo "Refusing broad mount already present at $TARGET" >&2
  exit 1
fi

for source in "$SOURCE"/*/expertise/irfs/IRFS.json; do
  agent="$(basename "$(dirname "$(dirname "$(dirname "$source")")")")"
  destination="$TARGET/$agent/expertise/irfs/IRFS.json"
  mkdir -p "$(dirname "$destination")"
  touch "$destination"
  if ! mountpoint -q "$destination"; then
    mount --bind "$source" "$destination"
    mount -o remount,bind,ro "$destination"
  fi
done
echo "Mounted only per-agent IRFS.json files read-only under $TARGET"
