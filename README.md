# Packeteer

Gondolin-isolated financial research agents live in `example_subagents/`. Add or remove valid agent directories without changing the codebase. Research output is ephemeral; persistent memory is restricted to allowlisted operational procedures.

```text
example_subagents/<agent>/   isolated workspace: only .pi and expertise
Memory_Foundry/              validation, deterministic Neo4j ingestion, packet generation
scripts/research-agent.sh    launch one research agent
scripts/packeteer-reconcile.sh  launch ingestion and packet reconciliation
```

Operational memory follows `IRFS.json -> validation -> Agent/OperationalEpisode/Procedure graph -> packet.json + packet-index.json`. Agents receive the compact JSON index through their local `packet-index` Pi extension at startup and read the full packet only when needed. See [example_subagents/README.md](example_subagents/README.md) and [Memory_Foundry/README.md](Memory_Foundry/README.md).
