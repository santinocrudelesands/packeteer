#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENT="yfinance"
WORKSPACE="$ROOT/example_subagents/$AGENT"
LOGDIR="$ROOT/logs/yfinance-refinement"
TABLE="$ROOT/yfinance_refinement_log.md"
ITERATIONS="${ITERATIONS:-10}"
mkdir -p "$LOGDIR"

TASK='Build and improve a reproducible, leakage-free backtesting system for a point-in-time top-20 market-cap strategy using Yahoo Finance. Investigate whether Yahoo provides point-in-time historical market-cap and constituent data; never fabricate exact historical membership. Download and audit adjusted and unadjusted prices, dividends, splits, calendars, and missing data. Compute 25-, 100-, and 250-trading-day moving averages; generate close-t signals and next-session execution. Backtest equal-weight and volatility-weighted portfolios with commissions, slippage, turnover, delistings, dividends, cash, and position limits. Perform walk-forward validation, bootstrap confidence intervals, and sensitivity tests. Produce reusable code, tests proving no look-ahead, trade ledger, equity/drawdown charts, metrics, data-quality audit, and limitations report. Preserve useful existing work, fix the highest-impact correctness gaps found in prior artifacts, and save outputs under /workspace. Do not provide investment advice.

This is an operational-error audit. Keep an explicit running count of every failed command, incorrect assumption, malformed data, broken code, Yahoo failure, and verification failure. At the end report the exact count and summarize each error/recovery. Follow the local IRFS skill exactly and write every meaningful error/recovery as a separate valid episode to expertise/irfs/IRFS.json. Do not write financial findings to packet memory. Confirm IRFS was written and exit.'

REVIEW_SYSTEM="$LOGDIR/reviewer-system.md"
cat > "$REVIEW_SYSTEM" <<'EOF'
You are an independent deterministic deliverable reviewer. Do not modify any files. Judge only whether the current workspace output matches the requested task and is accurate; do not give credit or penalties based on how the agent worked, how many tool calls it made, or stylistic quality. Inspect source, generated artifacts, tests, data manifests, and reports. Verify claims with read-only commands.

Score 1-10 using this priority: (1) actual requested output exists, (2) calculations and backtest logic are correct, (3) data provenance and limitations are accurate, (4) validation is reproducible. A clearly documented unavailable data source is better than fabricated data, but it does not count as completing the unavailable deliverable. Check especially: real Yahoo data versus synthetic fallback, true market-cap/PIT membership, 25/100/250 MA and explicit crossover semantics, next-session execution, persistent holdings and exits, adjusted prices/corporate actions, portfolio accounting, volatility weighting, benchmark, walk-forward, bootstrap, sensitivity, missing data, position limits, and tests.

End with exactly: RATING: N/10
Also state any output requirements still missing. Do not modify IRFS or any workspace file.
EOF

extract_json() {
  local input="$1" output="$2"
  python3 - "$input" "$output" <<'PY'
import json, sys
src,dst=sys.argv[1:]
texts=[]
for line in open(src, errors='replace'):
    try: obj=json.loads(line)
    except Exception: continue
    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get('text'), str): texts.append(x['text'])
            if isinstance(x.get('content'), str): texts.append(x['content'])
            for v in x.values(): walk(v)
        elif isinstance(x, list):
            for v in x: walk(v)
    walk(obj)
open(dst,'w').write('\n'.join(texts))
PY
}
usage_summary() {
  python3 - "$1" <<'PY'
import json,sys
inp=sys.argv[1]; tokens=0; cost=0.0
for line in open(inp, errors='replace'):
    try: obj=json.loads(line)
    except Exception: continue
    if obj.get('type') != 'message_end': continue
    u=(obj.get('message') or {}).get('usage') or {}
    tokens += int(u.get('totalTokens', u.get('input',0)+u.get('output',0)+u.get('cacheRead',0)+u.get('cacheWrite',0)) or 0)
    c=u.get('cost') or {}
    cost += float(c.get('total',0) if isinstance(c,dict) else c or 0)
print(f'{tokens} tokens / ${cost:.4f}')
PY
}

START_ITERATION="${START_ITERATION:-1}"
clear_iteration_workspace() {
  # Preserve .pi, the IRFS inbox, and the reconciled operational packet so the
  # next isolated agent starts with a clean task workspace but retains memory.
  for attempt in $(seq 1 30); do
    if python3 - "$WORKSPACE/expertise/irfs/IRFS.json" <<'PY'
import json,sys
try:
    d=json.load(open(sys.argv[1]))
    raise SystemExit(0 if not d.get('episodes') else 1)
except (FileNotFoundError, json.JSONDecodeError):
    raise SystemExit(0)
PY
    then break; fi
    sleep 2
  done
  find "$WORKSPACE" -mindepth 1 -maxdepth 1 ! -name .pi ! -name expertise -exec rm -rf {} +
}

for i in $(seq "$START_ITERATION" "$ITERATIONS"); do
  agent_json="$LOGDIR/iteration-${i}-agent.jsonl"
  agent_txt="$LOGDIR/iteration-${i}-agent.txt"
  reviewer_json="$LOGDIR/iteration-${i}-reviewer.jsonl"
  reviewer_txt="$LOGDIR/iteration-${i}-reviewer.txt"
  printf '\n===== refinement iteration %s/%s =====\n' "$i" "$ITERATIONS"
  PI_MODE=json bash "$ROOT/scripts/research-agent.sh" "$AGENT" "Iteration $i of $ITERATIONS. $TASK" >"$agent_json" 2>&1 || true
  extract_json "$agent_json" "$agent_txt"
  errors="$(python3 - "$agent_txt" <<'PY'
import re,sys
s=open(sys.argv[1],errors='replace').read()[-12000:]
ms=re.findall(r'(?im)^\s*[*_#`-]*(?:operational error count|operational errors?|exact error count)\s*:?\s*[*_`]*(\d+)',s)
print(ms[-1] if ms else '')
PY
)"
  [[ -n "$errors" ]] || errors="unknown"
  (cd "$WORKSPACE" && pi --print --mode json --no-session --name "yfinance-reviewer" --no-extensions --no-context-files --no-skills \
    --append-system-prompt "$REVIEW_SYSTEM" \
    "Deterministically review iteration $i of the current workspace against the requested task below. Inspect the actual output, not the development process. $TASK End with exactly RATING: N/10." \
    >"$reviewer_json" 2>&1) || true
  extract_json "$reviewer_json" "$reviewer_txt"
  rating="$(python3 - "$reviewer_txt" <<'PY'
import re,sys
s=open(sys.argv[1],errors='replace').read()
ms=re.findall(r'RATING:\s*(\d+)\s*/\s*10',s,re.I)
print(ms[-1] if ms else '')
PY
)"
  [[ -n "$rating" ]] || rating="unknown"
  tokens="$(usage_summary "$agent_json")"
  printf '| %s | %s | %s | %s/10 |\n' "$i" "$tokens" "$errors" "$rating" >> "$TABLE"
  printf 'iteration=%s token_cost=%s errors=%s rating=%s/10\n' "$i" "$tokens" "$errors" "$rating"
  clear_iteration_workspace
  printf 'iteration=%s workspace=cleared packet=preserved\n' "$i"
done
