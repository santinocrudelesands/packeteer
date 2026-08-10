# Packeteer

Gondolin-isolated financial research agents live in `example_subagents/`. Add or remove valid agent directories without changing the codebase. Every launch runs from a disposable copy under `.runtime/`, which is deleted after the run. Only requested outputs are retained under `database/<agent>/<run-id>/`; finalized operational IRFS events are handed to the existing watcher pipeline. Persistent memory is restricted to allowlisted operational procedures. After every yfinance promotion—even when the primary exits nonzero—the host records a lossless request and output manifest, copies the permanent `example_subagents/mirrors/yfinance-mirror/` configuration plus promoted evidence into a fresh disposable Gondolin workspace, and launches the request-driven mirror against that read-only snapshot. Disposable mirror evidence and `/output` are deleted; its validated evaluation is committed immutably under the durable run's `evaluations/`. The template defines no permanent output contract. Failed judgments produce a provenance-linked v3 operational-only mirror lesson through yfinance’s canonical IRFS outbox.

```text
example_subagents/<agent>/   permanent research-agent templates
example_subagents/mirrors/   permanent mirror configuration templates
Memory_Foundry/              validation, deterministic Neo4j ingestion, packet generation
scripts/research-agent.sh    launch one research agent
scripts/packeteer-reconcile.sh  launch ingestion and packet reconciliation
```

Operational memory follows `outbox/<episode_id>.json -> per-event validation -> SQLite queue -> Agent/OperationalEpisode/Procedure graph -> one immutable packet generation selected by .current`. Agents atomically rename complete temporary files into the outbox and fsync its directory; reconciliation archives only graph-confirmed events. Legacy `IRFS.json` remains safely supported during migration. See [example_subagents/README.md](example_subagents/README.md) and [Memory_Foundry/README.md](Memory_Foundry/README.md).
