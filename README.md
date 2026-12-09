# Packeteer

Packeteer runs financial-research agents in disposable [Gondolin](https://github.com/earendil-works/gondolin) workspaces and retains only explicitly promoted output. Its Pi yfinance example also evaluates that output with an isolated mirror agent and can turn validated operational lessons into deterministic agent memory.

This public release is a framework and a set of examples, not a complete financial-research product. Tracked research templates are `yfinance` and `financial-research` (both have Pi and experimental Prime Agent adapters), plus `bloomberg-research` (Prime Agent only, with a host-side browser bridge). The only automatic mirror evaluation and operational-memory failure lesson in the launchers are for `yfinance`, via `yfinance-mirror`. The `cleanup-crew/` add and merge janitors are separate Gondolin/Pi templates and scripts for graph maintenance, not steps in the example run or an automatic part of reconciliation. None of these agent names is a privileged built-in.

## Architecture and lifecycle

```text
example_subagents/yfinance/
  -> disposable isolated run under .runtime/
  -> promoted files in database/yfinance/<run-id>/
  -> disposable example_subagents/mirrors/yfinance-mirror/ evaluation
  -> database/yfinance/<run-id>/evaluations/<evaluation-id>.json
  -> validated IRFS event -> Memory Foundry -> Neo4j -> operational-memory packet
```

1. `scripts/research-agent.sh` copies the selected Pi research template's inputs into a disposable `.runtime/.../workspace/` directory and launches Pi through Gondolin. Runtime prompts, skills, and extensions are loaded from the host-side template and are not placed in the guest workspace.
2. The guest `/workspace` mount is read-only. The run can write durable deliverables only through its staged `/output` mount. Those files are promoted to `database/<agent>/<run-id>/`; the disposable workspace is deleted.
3. For `yfinance` only, the Pi launcher writes `run-manifest.json` and runs the mirror against a disposable, read-only copy of promoted evidence. The primary workspace is not exposed to the mirror. Other Pi templates currently have no automatic mirror or run manifest.
4. The validated yfinance mirror evaluation is stored beside the run. Failed evaluations may emit an operational-only IRFS lesson.
5. Memory Foundry validates operational events, queues them in SQLite, writes them deterministically to Neo4j, archives confirmed events, and publishes an immutable packet generation for later yfinance runs.

Financial facts, prices, recommendations, source text, and research conclusions are excluded from operational memory by the IRFS validation policy.

## Prerequisites

- Bash, Python 3 with `venv` and `pip`, `rsync`, Node.js >= 23.6.0, and npm (the Gondolin package lock declares this Node minimum)
- the `pi` CLI on `PATH` for the Pi launcher, plus its configured model-provider credentials
- QEMU installed and a Gondolin-supported host/runtime (see [Gondolin](https://github.com/earendil-works/gondolin) for host setup)
- a reachable Neo4j instance for ingestion and packet publication; local Python tests do not need one
- network access permitted by the runtime for the selected research task

The Prime Agent launcher is **experimental and not a portable one-command install**. It also needs `prime-agent`, `npx`, `uv`, a suitable `PRIME_GONDOLIN_IMAGE`, Prime authentication at `~/.prime/agent/auth.json`, a local Prime RLM package, and a Gondolin npm installation. Its defaults (`$HOME/pi-agents/software-engineer/.pi/extensions/gondolin` for `GONDOLIN_DIR` and `$HOME/.prime/agent/kernel-venv/lib/python3.11/site-packages/rlm` for `PRIME_GONDOLIN_RLM`) are developer-specific: set both variables to paths on **your** host, and configure the image for the launcher before trying it. `bloomberg-research` also needs `ego-browser` on `PATH` and authorized access to sources; the bridge does not bypass paywalls or authentication.

## Install and configure

From the repository root:

```bash
python3 -m venv Memory_Foundry/.venv
Memory_Foundry/.venv/bin/pip install -r Memory_Foundry/requirements.txt
npm ci --prefix example_subagents/yfinance/adapters/pi/.pi/extensions/gondolin
cp Memory_Foundry/.env.example Memory_Foundry/.env
```

For a Pi `financial-research` run, also run `npm ci --prefix example_subagents/financial-research/adapters/pi/.pi/extensions/gondolin`. These commands use tracked `package-lock.json` files. Edit `Memory_Foundry/.env` and replace the Neo4j credential placeholder. Do not commit `.env` or credentials. `SUBAGENTS_ROOT` and `INGESTION_QUEUE_FILE` may be omitted to use repository-relative defaults, or set to absolute paths for your checkout.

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

The mirror runs automatically after every **Pi yfinance** run, including a primary run that exits nonzero. The Pi `financial-research` launcher runs without a mirror. The Prime Agent launcher (`scripts/prime-research-agent.sh`) does not run the Pi evaluator or record IRFS events; it promotes output and writes its own run manifest. Its machine-specific setup is described above, not covered by the Pi install commands.

## Outputs

- Promoted research output: `database/<agent>/<run-id>/` (a run manifest is written for Pi `yfinance` and Prime runs)
- Pi yfinance mirror evaluation: `database/yfinance/<run-id>/evaluations/<evaluation-id>.json`
- Operational event inbox/archive: `example_subagents/yfinance/workspace/expertise/irfs/{outbox,processed,rejected}/`
- Current operational-memory packet selector: `example_subagents/yfinance/workspace/expertise/packet/.current`
- Local delivery queue: `Memory_Foundry/.ingestion-queue.sqlite3`
- Disposable execution state: `.runtime/` (deleted after each run and ignored by Git)

Generated database run directories are ignored by Git; `database/yfinance/.gitkeep` is retained in the repository. Other agents' database directories are created at run time.

## Test

Tests use in-memory fakes and do not require a live Neo4j instance:

```bash
Memory_Foundry/.venv/bin/python -m unittest discover -s Memory_Foundry/tests -v
```

## Security and data retention

Research agents and mirrors are untrusted workloads. The Pi primary agent receives a read-only `/workspace`, a separate read/write `/output`, a read-only packet mount, and a write-only IRFS mount. Runtime prompts, skills, and extensions stay outside the guest workspace. Keep provider and Neo4j credentials only in local configuration, never in templates, prompts, output, or commits. Gondolin isolation reduces exposure but does not make downloaded content trustworthy; review promoted files before sharing them.

Packeteer deletes disposable primary and mirror workspaces, but promoted run output, evaluations, the SQLite delivery queue, confirmed IRFS archives, Neo4j records, and immutable packet generations persist until an operator removes them. Establish retention and backup policies appropriate to the data being processed. Stop the pipeline and back up state before deleting queue, graph, archive, or packet data.

## Scope and disclaimer

The examples are research prototypes, not investment advice, a trading system, or a source of verified financial facts. Model output and downloaded or browser-visible sources can be inaccurate or malicious. Check citations and figures independently before using or sharing a report. You are responsible for provider costs, source access terms, credentials, data handling, and any decisions made from the results. No agent bypasses a paywall or grants access to restricted content. The Bloomberg example is independent and is not affiliated with or endorsed by Bloomberg; use it only with access you are authorized to use.

## Tracked examples and adapters

| Template | Pi launcher | Prime Agent launcher | Automatic mirror |
| --- | --- | --- | --- |
| [`yfinance`](example_subagents/yfinance/README.md) | Yes | Experimental | Pi only (`yfinance-mirror`) |
| [`financial-research`](example_subagents/financial-research/README.md) | Yes | Experimental | No |
| [`bloomberg-research`](example_subagents/bloomberg-research/README.md) | No | Experimental; requires host `ego-browser` bridge | No |

The Pi and Prime assets for the first two templates live under `adapters/pi/` and `adapters/prime-agent/`; shared prompts, roles, and workspace data live at each agent root. The Bloomberg example has only a Prime adapter. Prime uses RLM children in the guest, but does not share Pi's evaluator or IRFS recorder. The tracked [`cleanup-crew/add-janitor`](cleanup-crew/add-janitor/) and [`cleanup-crew/merge-janitor`](cleanup-crew/merge-janitor/) directories provide separate graph-maintenance agent assets and scripts; they are not automatically run by these launchers.

See [the example guide](example_subagents/README.md) and [Memory Foundry documentation](Memory_Foundry/README.md) for the template and operational-memory contracts.

## License

Packeteer is licensed under the [MIT License](LICENSE). The modified pi-mono Gondolin example files retain the upstream MIT copyright and license notice in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
