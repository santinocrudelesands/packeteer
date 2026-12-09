# Research-agent examples

This release includes three research-agent examples (`yfinance`, `financial-research`, and `bloomberg-research`) and a matching Pi evaluator for `yfinance`. The lifecycle and template contract below describe the Pi launcher, not every adapter:

```text
yfinance/                    research-agent template
  workspace/                  guest-visible research workspace
mirrors/yfinance-mirror/     host-run evaluator template
```

These are examples of Packeteer's filesystem contracts, not required agent names or built-in financial advice. The launcher and Memory Foundry discover valid research-agent directories from the filesystem, so additional agents can be added without registering them in application code. A custom mirror requires corresponding launcher/evaluation behavior; automatic mirror execution in this release is implemented for yfinance.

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

A valid **Pi** research-agent directory contains:

- `prompts/system.md` plus `adapters/pi/.pi/extensions/gondolin/` and `adapters/pi/.pi/skills/irfs/` (current adapter layout); the launcher also accepts the legacy `.pi/agents/research-system.md` and `.pi/` runtime layout
- `workspace/expertise/irfs/outbox/`, `processed/`, and `rejected/`
- `workspace/expertise/packet/.current`
- `workspace/expertise/packet/packet.json` and `packet-index.json`

The `subagent_name` in operational-memory JSON must match the directory name. Agents write complete events atomically to `workspace/expertise/irfs/outbox/<episode-id>.json`; the host validates them, reports invalid events under `rejected/`, and moves graph-confirmed events to `processed/`.

Memory packets are immutable generations under `workspace/expertise/packet/.packet-generations/`. Readers resolve `.current` once and use both packet files from that generation. The top-level packet symlinks are compatibility paths, not a coherent two-file snapshot interface.

## Filesystem-driven extension

To add another Pi research example, copy the yfinance or financial-research template, change its prompt/configuration and every operational-memory `subagent_name`, initialize an empty packet generation, and create `database/<agent-name>/.gitkeep`. The shipped yfinance packet is an empty baseline, not recorded operational history. The launcher will accept it when the template contract above is complete. Do not copy historical run output, processed events, credentials, or model-provider configuration.

Research output belongs under `database/<agent-name>/<run-id>/`; only subject-independent process lessons belong in operational memory. See [Memory Foundry](../Memory_Foundry/README.md) for validation, Neo4j ingestion, and packet publication details.
## Additional examples

`financial-research` supports both harnesses:

```bash
bash scripts/research-agent.sh financial-research "Compare two companies using cited public sources and save a report."
bash scripts/prime-research-agent.sh financial-research "Compare two companies using cited public sources and save /output/report.md."
```

Shared prompts, roles, workspace, and packet data live under `financial-research/`. Pi and Prime Agent runtime assets live under its harness adapters. Both use read-only `/workspace` and writable `/output`; the Prime adapter is intentionally minimal and currently has no evaluator or IRFS recorder.

`bloomberg-research` is a Prime-only experimental example that needs the host-side `ego-browser` bridge and authorized access to any sources. It has no automatic mirror or Pi adapter. See [its README](bloomberg-research/README.md).
