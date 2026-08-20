#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENT="${1:-}"
[[ "$AGENT" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || { echo "Invalid agent name: $AGENT" >&2; exit 2; }
TEMPLATE="$ROOT/example_subagents/$AGENT"
[[ -f "$TEMPLATE/agent.yaml" ]] || { echo "Missing agent.yaml: $TEMPLATE" >&2; exit 2; }
[[ -f "$TEMPLATE/adapters/prime-agent/agent.yaml" ]] || { echo "Missing Prime adapter: $TEMPLATE" >&2; exit 2; }
[[ -f "$TEMPLATE/prompts/system.md" ]] || { echo "Missing Prime system prompt" >&2; exit 2; }
shift
PROMPT="${*:-Research the requested question and save the cited report to /output/report.md.}"
RUN_ROOT="$(mktemp -d "$ROOT/.runtime/prime-research-agent.${AGENT}.XXXXXXXX")"
RUN_ID="${PACKETEER_RUN_ID:-$(python3 -c 'import uuid; print(uuid.uuid4())')}"
WORKSPACE="$RUN_ROOT/workspace"
OUTPUT="$RUN_ROOT/output"
PERSISTENT="$ROOT/database/$AGENT/$RUN_ID"
mkdir -p "$WORKSPACE" "$OUTPUT" "$(dirname "$PERSISTENT")"
if ! mkdir "$PERSISTENT"; then echo "Refusing to reuse run output: $PERSISTENT" >&2; exit 2; fi
trap 'rm -rf "$RUN_ROOT"' EXIT INT TERM
rsync -a --exclude='.DS_Store' --exclude='expertise/irfs/***' "$TEMPLATE/workspace/" "$WORKSPACE/"
# Keep the Prime process and prompt outside the guest workspace.
GONDOLIN_DIR="${GONDOLIN_DIR:-$HOME/pi-agents/software-engineer/.pi/extensions/gondolin}"
IMAGE="${PRIME_GONDOLIN_IMAGE:-prime-agent:latest}"
PRIME_BIN="$(command -v prime-agent)"
PRIME_REAL="$(realpath "$PRIME_BIN")"
PRIME_ROOT="$(cd "$(dirname "$PRIME_REAL")/../.." && pwd)"
SEED="$(mktemp -d "$RUN_ROOT/seed.XXXXXX")"
terminate_tree() {
  local parent="$1" child
  for child in $(pgrep -P "$parent" 2>/dev/null || true); do
    terminate_tree "$child"
  done
  kill -TERM "$parent" 2>/dev/null || true
}
cleanup() {
  if [[ -n "${GONDOLIN_PID:-}" ]]; then terminate_tree "$GONDOLIN_PID"; fi
  if [[ -n "${BROWSER_PID:-}" ]]; then terminate_tree "$BROWSER_PID"; fi
  rm -rf "$RUN_ROOT" "$SEED"
}
trap cleanup EXIT INT TERM
RLM_SRC="${PRIME_GONDOLIN_RLM:-$HOME/.prime/agent/kernel-venv/lib/python3.11/site-packages/rlm}"
[[ -d "$GONDOLIN_DIR/node_modules/@earendil-works/gondolin" ]] || { echo "Gondolin package not found: $GONDOLIN_DIR" >&2; exit 2; }
[[ -f "$HOME/.prime/agent/auth.json" ]] || { echo "Missing Prime Agent credentials" >&2; exit 2; }
[[ -d "$RLM_SRC" ]] || { echo "Missing rlm runtime: $RLM_SRC" >&2; exit 2; }
cp -R "$RLM_SRC" "$SEED/rlm"
NETWORK_ARGS=(
  --allow-host api.openai.com
  --allow-host chatgpt.com
  --allow-host auth.openai.com
  --allow-host openai.com
  --allow-host pypi.org
  --allow-host files.pythonhosted.org
)
if [[ -f "$TEMPLATE/network/allowlist.txt" ]]; then
  while IFS= read -r host || [[ -n "$host" ]]; do
    host="${host%%#*}"; host="${host//[[:space:]]/}"
    [[ -z "$host" ]] && continue
    [[ "$host" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "Invalid network host: $host" >&2; exit 2; }
    NETWORK_ARGS+=(--allow-host "$host")
  done < "$TEMPLATE/network/allowlist.txt"
fi
PROMPT_Q="$(printf '%q' "$PROMPT")"
BROWSER_ARGS=()
BROWSER_MOUNTS=()
if grep -q '^browser_bridge: true$' "$TEMPLATE/adapters/prime-agent/agent.yaml"; then
  command -v ego-browser >/dev/null || { echo "ego-browser is required for this agent" >&2; exit 2; }
  python3 "$ROOT/scripts/ego-browser-bridge.py" --host 127.0.0.1 --port 8765 >"$RUN_ROOT/browser-bridge.log" 2>&1 &
  BROWSER_PID=$!
  BROWSER_ARGS=(--tcp-map browser.bridge:8765=127.0.0.1:8765)
  BROWSER_MOUNTS=(--mount-hostfs "$TEMPLATE/adapters/prime-agent/skills:/prime-skills:ro")
fi
cd "$GONDOLIN_DIR"
set +e
npx @earendil-works/gondolin exec \
  --image "$IMAGE" \
  --mount-hostfs "$WORKSPACE:/workspace:ro" \
  --mount-hostfs "$OUTPUT:/output" \
  --mount-hostfs "$TEMPLATE/prompts:/prompts:ro" \
  --mount-hostfs "$PRIME_ROOT:/prime-agent:ro" \
  --mount-hostfs "$HOME/.prime/agent:/seed-config:ro" \
  --mount-hostfs "$SEED:/seed-runtime:ro" \
  ${BROWSER_MOUNTS[@]+"${BROWSER_MOUNTS[@]}"} \
  ${BROWSER_ARGS[@]+"${BROWSER_ARGS[@]}"} \
  "${NETWORK_ARGS[@]}" \
  --dns synthetic -- /bin/sh -lc "
    set -e
    mkdir -p /root/.prime/agent
    cp /seed-config/auth.json /root/.prime/agent/auth.json
    uv venv --system-site-packages --python /usr/bin/python3 /root/kernel-venv
    uv pip install --python /root/kernel-venv/bin/python tyro
    mkdir -p /root/kernel-venv/lib/python3.12/site-packages
    cp -R /seed-runtime/rlm /root/kernel-venv/lib/python3.12/site-packages/rlm
    export HOME=/root PRIME_AGENT_KERNEL_VENV=/root/kernel-venv PRIME_AGENT_KERNEL_PYTHON=/root/kernel-venv/bin/python
    exec /usr/bin/node /prime-agent/dist/bundle/cli.js --cwd /workspace --no-session --no-skills --no-extensions --no-context-files --append-system-prompt \"\$(cat /prompts/system.md)\" -p $PROMPT_Q
  " &
GONDOLIN_PID=$!
wait "$GONDOLIN_PID"
status=$?
GONDOLIN_PID=""
set -e
rsync -a "$OUTPUT/" "$PERSISTENT/"
python3 - "$PERSISTENT/run-manifest.json" "$AGENT" "$RUN_ID" "$status" "$PROMPT" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
path=Path(sys.argv[1]); root=path.parent
files=[]
for f in sorted(root.rglob('*')):
    if f.is_file() and f.name != path.name:
        files.append(str(f.relative_to(root)))
path.write_text(json.dumps({'schema_version':1,'agent':sys.argv[2],'run_id':sys.argv[3],'primary_exit_status':int(sys.argv[4]),'request':sys.argv[5],'promoted_at':datetime.now(timezone.utc).isoformat(),'output':{'promoted_files':files}},indent=2)+'\n')
PY
exit "$status"
