#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENT="${1:-}"
[[ "$AGENT" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || {
  echo "Invalid agent name: $AGENT" >&2
  exit 2
}
TEMPLATE="$ROOT/example_subagents/$AGENT"
TEMPLATE_WORKSPACE="$TEMPLATE/workspace"
if [[ -d "$TEMPLATE/adapters/pi" ]]; then
  TEMPLATE_RUNTIME="$TEMPLATE/adapters/pi"
  SYSTEM_PROMPT="$TEMPLATE/prompts/system.md"
else
  # Backward-compatible layout for existing Pi-only agents such as yfinance.
  TEMPLATE_RUNTIME="$TEMPLATE"
  SYSTEM_PROMPT="$TEMPLATE/.pi/agents/research-system.md"
fi
for required in \
  "$SYSTEM_PROMPT" \
  "$TEMPLATE_RUNTIME/.pi/extensions/gondolin" \
  "$TEMPLATE_RUNTIME/.pi/skills/irfs" \
  "$TEMPLATE_WORKSPACE/expertise/irfs/outbox" \
  "$TEMPLATE_WORKSPACE/expertise/irfs/processed" \
  "$TEMPLATE_WORKSPACE/expertise/irfs/rejected" \
  "$TEMPLATE_WORKSPACE/expertise/packet/.current" \
  "$TEMPLATE_WORKSPACE/expertise/packet/packet.json" \
  "$TEMPLATE_WORKSPACE/expertise/packet/packet-index.json"; do
  [[ -e "$required" ]] || {
    echo "Invalid or incomplete workspace for $AGENT: missing $required" >&2
    exit 2
  }
done
# Pin one immutable packet generation before copying anything. The legacy
# packet.json and packet-index.json names remain available, but are not a
# coherent-pair interface when opened independently.
PACKET_SNAPSHOT="$(python3 - "$TEMPLATE_WORKSPACE/expertise/packet" <<'PY'
import sys
from pathlib import Path

directory = Path(sys.argv[1]).resolve()
snapshot = (directory / ".current").resolve(strict=True)
if snapshot.parent != directory / ".packet-generations":
    raise SystemExit(f"Invalid packet snapshot target: {snapshot}")
for name in ("packet.json", "packet-index.json"):
    if not (snapshot / name).is_file():
        raise SystemExit(f"Incomplete packet snapshot: {snapshot / name}")
print(snapshot)
PY
)"
shift
# Preserve the exact argument vector passed to the primary Pi agent. Shell
# arguments cannot contain NUL, so a JSON string array is lossless here.
PRIMARY_REQUEST=("$@")

# Every session runs from a disposable copy. The guest allocation is the
# explicitly named workspace directory; host-side runtime assets stay outside it.
mkdir -p "$ROOT/.runtime"
RUN_ROOT="$(mktemp -d "$ROOT/.runtime/research-agent.${AGENT}.XXXXXXXX")"
# UUID run identities can be safely carried into v3 mirror provenance.
RUN_ID="${PACKETEER_RUN_ID:-$(python3 -c 'import uuid; print(uuid.uuid4())')}"
python3 - "$RUN_ID" <<'PY'
import sys
import uuid
if str(uuid.UUID(sys.argv[1])) != sys.argv[1].lower():
    raise SystemExit("PACKETEER_RUN_ID must be a UUID")
PY
WORKSPACE="$RUN_ROOT/example_subagents/$AGENT/workspace"
STAGED_OUTPUT="$RUN_ROOT/database/$AGENT"
PERSISTENT_OUTPUT="$ROOT/database/$AGENT/$RUN_ID"
CANONICAL_OUTBOX="$TEMPLATE_WORKSPACE/expertise/irfs/outbox"
# mkdir is the reservation: only one concurrent launch can own this run ID.
mkdir -p "$(dirname "$PERSISTENT_OUTPUT")"
if ! mkdir "$PERSISTENT_OUTPUT"; then
  echo "Refusing to reuse existing run output: $PERSISTENT_OUTPUT" >&2
  exit 2
fi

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
  --exclude='.pi/' \
  "$TEMPLATE_WORKSPACE/" "$WORKSPACE/"
# rsync may overlap a host publication, so replace its copied selector with
# the generation pinned above. That generation is immutable and retained.
mkdir -p "$WORKSPACE/expertise/packet"
# Keep only the pinned packet generation in the guest. Legacy top-level packet
# copies and other generations are host-side compatibility data, not inputs.
rm -f "$WORKSPACE/expertise/packet/.current" \
  "$WORKSPACE/expertise/packet/packet.json" \
  "$WORKSPACE/expertise/packet/packet-index.json"
rm -rf "$WORKSPACE/expertise/packet/.packet-generations" \
  "$WORKSPACE/expertise/packet/.session-snapshot"
cp -a "$PACKET_SNAPSHOT" "$WORKSPACE/expertise/packet/.session-snapshot"
ln -s .session-snapshot "$WORKSPACE/expertise/packet/.current"
mkdir -p \
  "$WORKSPACE/expertise/irfs/outbox" \
  "$WORKSPACE/expertise/irfs/processed" \
  "$WORKSPACE/expertise/irfs/rejected"

# Load extensions from the trusted host-side template; they are not exposed
# inside the guest workspace. This keeps agent discovery filesystem-driven.
extensions=(--extension "$TEMPLATE_RUNTIME/.pi/extensions/gondolin")
for extension in "$TEMPLATE_RUNTIME/.pi/extensions"/*; do
  [[ -d "$extension" && "$(basename "$extension")" != "gondolin" ]] || continue
  extensions+=(--extension "$extension")
done

set +e
(
  cd "$WORKSPACE"
  pi --print --mode "${PI_MODE:-text}" --no-session --name "$AGENT" --no-extensions --no-context-files --no-skills \
    --skill "$TEMPLATE_RUNTIME/.pi/skills/irfs" \
    "${extensions[@]}" \
    --append-system-prompt "$SYSTEM_PROMPT" "$@"
)
agent_status=$?
set -e

# Hand off only newly finalized IRFS events to the existing, watcher-owned
# outbox. A hidden temporary destination prevents the watcher seeing a partial
# copy. Invalid events remain the watcher's responsibility to reject.
handoff_failed=0
IRFS_LIST="$RUN_ROOT/irfs-events"
find "$WORKSPACE/expertise/irfs/outbox" -maxdepth 1 -type f -name '*.json' -print0 > "$IRFS_LIST"
while IFS= read -r -d '' event; do
  filename="$(basename "$event")"
  if [[ ! "$filename" =~ ^[0-9a-fA-F-]{36}\.json$ ]]; then
    echo "Ignoring invalid IRFS event filename: $filename" >&2
    handoff_failed=1
    continue
  fi
  destination="$CANONICAL_OUTBOX/$filename"
  temporary="$(mktemp "$CANONICAL_OUTBOX/.${filename}.XXXXXXXX.tmp")"
  if ! cp "$event" "$temporary" || ! ln "$temporary" "$destination"; then
    echo "Refusing to overwrite or unable to hand off IRFS event: $destination" >&2
    handoff_failed=1
  fi
  rm -f "$temporary"
done < "$IRFS_LIST"

# Requested research deliverables are retained even when the agent reports a
# failure, so partial output is available for review. Everything else remains
# under RUN_ROOT and is deleted by the EXIT trap.
rsync -a "$STAGED_OUTPUT/" "$PERSISTENT_OUTPUT/"

# The mirror is host-side and sees only this durable promoted directory. It is
# deliberately run even when pi returned a nonzero status.
if [[ "$AGENT" == "yfinance" ]]; then
  EVALUATION_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  MANIFEST="$PERSISTENT_OUTPUT/run-manifest.json"
  python3 - "$MANIFEST" "$ROOT" "$RUN_ID" "$EVALUATION_ID" "$agent_status" "${PRIMARY_REQUEST[@]}" <<'PY'
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

path = Path(sys.argv[1])
root = Path(sys.argv[2])
files = []
for output in sorted(path.parent.rglob("*")):
    metadata = {"path": str(output.relative_to(path.parent))}
    if output.is_symlink():
        files.append(metadata | {"type": "symlink"})
    elif output.is_file():
        with output.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        files.append(metadata | {"type": "file", "size_bytes": output.stat().st_size, "sha256": digest})
data = {
    "schema_version": 1,
    "agent": "yfinance",
    "run_id": sys.argv[3],
    "evaluation_id": sys.argv[4],
    "primary_exit_status": int(sys.argv[5]),
    "request": {"representation": "argv", "argv": sys.argv[6:]},
    "promoted_at": datetime.now(timezone.utc).isoformat(),
    "output": {
        "directory": str(path.parent.relative_to(root)),
        "promoted_files": files,
        "evaluation": f"evaluations/{sys.argv[4]}.json",
    },
}
temporary = path.parent / f".{path.name}.tmp"
with temporary.open("x", encoding="utf-8") as file:
    json.dump(data, file, ensure_ascii=False, indent=2, sort_keys=True)
    file.write("\n")
    file.flush()
    os.fsync(file.fileno())
os.replace(temporary, path)
directory_fd = os.open(path.parent, os.O_RDONLY)
try:
    os.fsync(directory_fd)
finally:
    os.close(directory_fd)
PY
  if ! python3 "$ROOT/scripts/yfinance-mirror.py" \
    --run-dir "$PERSISTENT_OUTPUT" --run-id "$RUN_ID" --evaluation-id "$EVALUATION_ID" \
    --manifest "$MANIFEST"; then
    echo "yfinance mirror failed" >&2
    handoff_failed=1
  fi
fi

if [[ "$handoff_failed" -ne 0 ]]; then
  exit 1
fi
exit "$agent_status"
