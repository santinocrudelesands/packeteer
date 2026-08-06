# Packeteer

Ten Gondolin-isolated financial research agents live in `example_subagents/`. Their research output is ephemeral; persistent IRFS, Graphiti, and packet memory is restricted to reusable operational process lessons.

```text
example_subagents/<agent>/   isolated workspace: only .pi and expertise
Memory_Foundry/              host-only validation, Graphiti ingestion, routing
Packeteer_Subagent/          generic isolated per-agent packet reconciler
scripts/research-agent.sh    launch one research agent
scripts/packeteer-reconcile.sh  launch watcher and Neo4j router
```

Start with [example_subagents/README.md](example_subagents/README.md) for research-agent launch instructions and [Memory_Foundry/README.md](Memory_Foundry/README.md) for credentials, ten-agent operation, firewall behavior, isolation, mounts, and tests.
