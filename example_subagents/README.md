# Example subagent: yfinance

This release includes one research-agent example and one matching evaluator:

```text
yfinance/                    research-agent template
  workspace/                  guest-visible research workspace
mirrors/yfinance-mirror/     host-run evaluator template
```

Both are examples of Packeteer's filesystem contracts, not required agent names or built-in financial advice. The launcher and Memory Foundry discover valid research-agent directories from the filesystem, so additional agents can be added without registering them in application code. A custom mirror requires corresponding launcher/evaluation behavior; automatic mirror execution in this release is implemented for yfinance.

## Run lifecycle

```text
yfinance template
  -> disposable .runtime workspace
  -> staged /output
  -> database/yfinance/<run-id>/
  -> disposable yfinance-mirror evaluation
  -> database/yfinance/<run-id>/evaluations/
  -> operational-only IRFS validation and memory reconciliation
```

Run the example from the repository root:

```bash
bash scripts/research-agent.sh yfinance "Research a market question and save the requested report."
```

Each launch copies only the research inputs from `yfinance/` to a disposable `workspace/` directory. The guest `/workspace` mount is read-only and excludes `.pi` runtime assets; prompts, skills, and extensions are loaded host-side. The staged `database/yfinance/` directory is writable as `/output`. Only files written there are promoted to `database/yfinance/<run-id>/`; temporary scripts, downloads, caches, and workspace files are deleted.

After promotion, the host writes `run-manifest.json` and copies `mirrors/yfinance-mirror/` into a separate disposable workspace. The mirror receives only the original request metadata and promoted evidence, not the primary workspace or durable run directory. Its validated judgment is committed under `evaluations/`. A failed judgment can emit one provenance-linked, operational-only lesson through yfinance's IRFS outbox.

## Template contract

A valid research-agent directory contains:

- `.pi/agents/research-system.md`
- `.pi/extensions/gondolin/`
- `.pi/skills/irfs/`
- `workspace/expertise/irfs/outbox/`, `processed/`, and `rejected/`
- `workspace/expertise/packet/.current`
- `workspace/expertise/packet/packet.json` and `packet-index.json`

The `subagent_name` in operational-memory JSON must match the directory name. Agents write complete events atomically to `workspace/expertise/irfs/outbox/<episode-id>.json`; the host validates them, reports invalid events under `rejected/`, and moves graph-confirmed events to `processed/`.

Memory packets are immutable generations under `workspace/expertise/packet/.packet-generations/`. Readers resolve `.current` once and use both packet files from that generation. The top-level packet symlinks are compatibility paths, not a coherent two-file snapshot interface.

## Filesystem-driven extension

To add another research example, copy the yfinance template, change its prompt/configuration and every operational-memory `subagent_name`, initialize an empty packet generation, and create `database/<agent-name>/.gitkeep`. The launcher will accept it when the template contract above is complete. Do not copy historical run output, processed events, credentials, or model-provider configuration.

Research output belongs under `database/<agent-name>/<run-id>/`; only subject-independent process lessons belong in operational memory. See [Memory Foundry](../Memory_Foundry/README.md) for validation, Neo4j ingestion, and packet publication details.
## Financial research examples

Two minimal examples show the same research contract with different harnesses:

```bash
bash scripts/research-agent.sh financial-research-pi "Compare two companies using cited public sources and save a report."
bash scripts/prime-research-agent.sh financial-research-prime "Compare two companies using cited public sources and save /output/report.md."
```

`financial-research-pi` uses the Packeteer Pi/Gondolin integration. `financial-research-prime` uses Prime Agent and RLM inside a Gondolin guest. Both use read-only `/workspace` and writable `/output`; the Prime example is intentionally minimal and currently has no evaluator or IRFS recorder.

