# Packeteer

Packeteer runs financial-research agents in disposable [Gondolin](https://github.com/earendil-works/gondolin) workspaces, retains only explicitly promoted output, evaluates that output with an isolated mirror agent, and turns validated operational lessons into deterministic agent memory.

This public release contains one example research agent, `yfinance`, and its evaluator, `yfinance-mirror`. They demonstrate the framework; they are not privileged built-ins or a complete financial-research product.

## Architecture and lifecycle

```text
example_subagents/yfinance/
  -> disposable isolated run under .runtime/
  -> promoted files in database/yfinance/<run-id>/
  -> disposable example_subagents/mirrors/yfinance-mirror/ evaluation
  -> database/yfinance/<run-id>/evaluations/<evaluation-id>.json
  -> validated IRFS event -> Memory Foundry -> Neo4j -> operational-memory packet
```

1. `scripts/research-agent.sh` copies the yfinance research inputs into a disposable `.runtime/.../workspace/` directory and launches Pi through Gondolin. Runtime prompts, skills, and extensions are loaded from the host-side template and are not placed in the guest workspace.
2. The guest `/workspace` mount is read-only. The run can write durable deliverables only through its staged `/output` mount. Those files are promoted to `database/yfinance/<run-id>/`; the disposable workspace is deleted.
3. The launcher writes `run-manifest.json` and runs the yfinance mirror against a disposable, read-only copy of the promoted evidence. The primary workspace is not exposed to the mirror.
4. The validated mirror evaluation is stored beside the run. Failed evaluations may emit an operational-only IRFS lesson.
5. Memory Foundry validates operational events, queues them in SQLite, writes them deterministically to Neo4j, archives confirmed events, and publishes an immutable packet generation for later yfinance runs.

Financial facts, prices, recommendations, source text, and research conclusions are excluded from operational memory by the IRFS validation policy.

## Prerequisites

- Bash, Python 3, `rsync`, Node.js, and npm
- the `pi` CLI available on `PATH`
- a Gondolin-supported host/runtime
- a reachable Neo4j instance for the operational-memory pipeline
- any model-provider credentials required by your Pi configuration
- network access required by the example's yfinance research task

## Install and configure

From the repository root:

```bash
python3 -m venv Memory_Foundry/.venv
Memory_Foundry/.venv/bin/pip install -r Memory_Foundry/requirements.txt
npm ci --prefix example_subagents/yfinance/.pi/extensions/gondolin
cp Memory_Foundry/.env.example Memory_Foundry/.env
```

Edit `Memory_Foundry/.env`. Replace only the documented placeholders; do not commit `.env` or credentials. `SUBAGENTS_ROOT` and `INGESTION_QUEUE_FILE` may be omitted to use repository-relative defaults, or set to absolute paths for your checkout.

## Run

Start the operational-memory watcher and reconciler in one terminal:

```bash
bash scripts/packeteer-reconcile.sh
```

Run the example in another terminal:

```bash
bash scripts/research-agent.sh yfinance "Compare the recent performance of AAPL and MSFT and save a concise report."
```

Run one reconciliation cycle or inspect queue status with:

```bash
bash scripts/packeteer-reconcile.sh --once
bash scripts/ingestion-status.sh
```

The mirror runs automatically after every yfinance run, including a primary run that exits nonzero.

## Outputs

- Research output and manifest: `database/yfinance/<run-id>/`
- Mirror evaluation: `database/yfinance/<run-id>/evaluations/<evaluation-id>.json`
- Operational event inbox/archive: `example_subagents/yfinance/workspace/expertise/irfs/{outbox,processed,rejected}/`
- Current operational-memory packet selector: `example_subagents/yfinance/workspace/expertise/packet/.current`
- Local delivery queue: `Memory_Foundry/.ingestion-queue.sqlite3`
- Disposable execution state: `.runtime/` (deleted after each run and ignored by Git)

Generated database run directories are ignored by Git; only `database/yfinance/.gitkeep` is retained in the repository.

## Test

Tests use in-memory fakes and do not require a live Neo4j instance:

```bash
Memory_Foundry/.venv/bin/python -m unittest discover -s Memory_Foundry/tests -v
```

## Security and data retention

Research agents and mirrors are untrusted workloads. The primary agent receives a read-only `/workspace`, a separate read/write `/output`, a read-only packet mount, and a write-only IRFS mount. Runtime prompts, skills, and extensions stay outside the guest workspace. Keep provider and Neo4j credentials only in local configuration, never in templates, prompts, output, or commits. Gondolin isolation reduces exposure but does not make downloaded content trustworthy; review promoted files before sharing them.

Packeteer deletes disposable primary and mirror workspaces, but promoted run output, evaluations, the SQLite delivery queue, confirmed IRFS archives, Neo4j records, and immutable packet generations persist until an operator removes them. Establish retention and backup policies appropriate to the data being processed. Stop the pipeline and back up state before deleting queue, graph, archive, or packet data.

See [the example guide](example_subagents/README.md) and [Memory Foundry documentation](Memory_Foundry/README.md) for the template and operational-memory contracts.
## Harness examples

`example_subagents/financial-research` is one canonical agent with two adapters:

- Pi with the existing Packeteer Gondolin and memory contracts.
- Prime Agent with RLM children inside a Gondolin guest.

Shared research behavior stays in the agent root; harness-specific runtime assets stay under `adapters/`. The Prime adapter is a runtime experiment and does not yet share the Pi evaluator or IRFS recorder.

