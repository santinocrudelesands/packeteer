# Memory Foundry: deterministic operational memory

Memory Foundry persists only allowlisted operational lessons. Financial facts, company research, prices, metrics, forecasts, valuations, theses, recommendations, source text, and prior conclusions are rejected by the closed IRFS schema and procedure allowlist.

## Flow

```text
example_subagents/<agent>/expertise/irfs/IRFS.json
  -> schema, identity, category, result, and procedure validation
  -> SQLite delivery queue
  -> deterministic Neo4j MERGE
  -> agent-scoped Neo4j query
  -> example_subagents/<agent>/expertise/packet/packet.json
```

The graph contains only:

```text
(:Agent)-[:RECORDED]->(:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(:Procedure)
```

Packets remain schema version 2 as the complete canonical JSON packet. Each reusable procedure is a packet section with an `episodes` array containing the complete operational evidence for every episode that observed that procedure. Procedure sections are deduplicated; episode evidence is not. Reconciliation also writes `packet-index.json`, a compact JSON projection containing procedure summaries for startup progressive disclosure; it is derived from `packet.json` and is not a second source of truth.

`Agent` and `OperationalEpisode` use `group_id=operational-memory-<agent>`. `Procedure` is a shared allowlisted catalog node and has no `group_id`. Ingestion uses unique constraints for `Agent.slug`, `OperationalEpisode.episode_id`, and `Procedure.procedure_key`, plus `MERGE` for both relationships. Repeated ingestion is idempotent, and an episode ID already owned by another agent is rejected.

Packet generation starts from the target agent, checks both episode routing fields, and carries the complete episode evidence into the packet:

```cypher
MATCH (a:Agent {slug: $agent_slug})-[:RECORDED]->(e:OperationalEpisode)
      -[:OBSERVED_PROCEDURE]->(p:Procedure)
WHERE e.group_id = $group_id
  AND e.agent_slug = $agent_slug
  AND p.allowed = true
RETURN e.episode_id, e.category, e.result, e.recorded_at, p.text
ORDER BY e.recorded_at, e.episode_id
```

There is no inference, model call, extraction, or snapshot dependency in either direction.

## Rich procedures

Procedures are agent-authored rather than selected from a fixed vocabulary. Each procedure contains a name, definition, applicability conditions, avoidance conditions, and ordered operational steps. The host validates every field for operational-only content, rejects URLs and financial/research content, and groups equivalent procedure objects by deterministic hash.

## Install and run

```bash
cd Memory_Foundry
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
cd ..
./scripts/packeteer-reconcile.sh
./scripts/packeteer-reconcile.sh --once
scripts/ingestion-status.sh
```

Tests need no live Neo4j instance:

```bash
python3 -m unittest discover -s Memory_Foundry/tests -v
```

## Rollback

Stop the watcher and monitor, then restore the prior code, dependencies, and data source. The deterministic labels and relationships can be retained for migration or removed explicitly after backup. `packet.json` remains a normal file and can be restored independently. Do not delete Neo4j data as part of an application rollback unless a verified backup exists.
