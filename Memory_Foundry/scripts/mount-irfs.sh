#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE="$(cd "$ROOT/../Example_Subagent/expertise/irfs" && pwd)"
TARGET="$ROOT/irfs"
mkdir -p "$TARGET"

if [[ "$(uname -s)" != "Linux" ]]; then
  cat >&2 <<EOF
A host bind mount requires a Linux/Gondolin runtime.
Source: $SOURCE
Target: $TARGET
For Docker, use: $SOURCE:/workspace/irfs:ro
EOF
  exit 1
fi

if mountpoint -q "$TARGET"; then
  echo "$TARGET is already mounted"
  exit 0
fi
mount --bind "$SOURCE" "$TARGET"
mount -o remount,bind,ro "$TARGET"
echo "Mounted $SOURCE read-only at $TARGET"
