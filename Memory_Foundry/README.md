# Memory Foundry: deterministic operational memory

Memory Foundry persists only allowlisted operational lessons. Financial facts, company research, prices, metrics, forecasts, valuations, theses, recommendations, source text, and prior conclusions are rejected by the closed IRFS schema and procedure allowlist.

## Flow

```text
example_subagents/<agent>/Workspace/expertise/irfs/outbox/<episode_id>.json
  -> independent schema, identity, category, result, and procedure validation
  -> SQLite delivery queue
  -> deterministic Neo4j MERGE
  -> agent-scoped Neo4j query
  -> processed/<episode_id>.json + read-only packet.json / packet-index.json
```

Each event is one closed envelope containing `subagent_name` and one rich `episode`. Version 2 events remain supported for migration. Version 3 adds a required closed `episode.provenance` object: `{source, writer, run_id, evaluation_id}`. `source` is `subagent` or `mirror`; mirror events require an evaluation UUID, while subagent events require `evaluation_id: null`. Provenance identifies who recorded a lesson without changing the target agent named by `subagent_name`. Writers create a hidden temporary file such as `.UUID.json.tmp`, flush it, atomically rename it to `outbox/UUID.json`, then fsync the outbox directory so the commit survives a crash. The watcher discovers only final `*.json` names, so partial or uncommitted files are invisible. Final filenames must match the episode UUID and are immutable.

Validation is event-scoped. A bad event cannot block valid siblings and is never automatically deleted. The watcher writes `rejected/<source>.rejection.json` with the episode ID when available, field/path when known, reason, and timestamp; the original remains in `outbox/`. Valid events enter SQLite only after the operational firewall passes. Queue identity is `(agent, episode_id)`: exact duplicates are no-ops, while reuse of an ID with different content is rejected. A durable SQLite completion ledger preserves idempotency even after completed delivery jobs are pruned.

The graph contains only:

```text
(:Agent)-[:RECORDED]->(:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(:Procedure)
```

Packets are emitted as schema version 3 and retain episode provenance as part of the complete canonical operational evidence. The packet validator also accepts existing schema version 2 packets during migration. Each reusable procedure is a packet section with an `episodes` array containing the complete operational evidence for every episode that observed that procedure. Procedure sections are deduplicated; episode evidence is not. Reconciliation writes each packet and its derived compact `packet-index.json` into one immutable `.packet-generations/<id>/` directory, then atomically switches `.current`.

Coherent readers must resolve `Workspace/expertise/packet/.current` **once** and open both files beneath that resolved immutable directory. Resolving `.current` separately for each file can cross a publication. The top-level `packet.json` and `packet-index.json` symlinks remain compatibility names for consumers that need only one file; independently opening both legacy names is not a coherent-pair interface. Old generations are retained for readers that already resolved one. The launcher and packet-index extension pin one generation per session.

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

There is no inference, model call, extraction, or snapshot dependency in either direction. Packets remain deterministic and agent-read-only.

## Reconciliation and migration

After a complete packet generation is validated and atomically published through `.current`, reconciliation compares each source episode’s complete canonical digest with graph evidence. Only exact matches move from `outbox/` to immutable `processed/`. Invalid, conflicting, failed, or merely queued files remain untouched.

`IRFS.json` remains a supported legacy source. The watcher validates and queues each legacy array entry independently, so one invalid entry does not hide valid siblings. Reconciliation removes only independently valid entries whose complete content is confirmed in Neo4j; invalid and unprocessed entries remain in the legacy file. New agents and sessions must use the outbox protocol. No bulk migration is required: start the updated watcher and reconciler and let them drain existing legacy entries safely.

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

Stop the watcher and monitor, then restore the prior code, dependencies, and data source. The deterministic labels and relationships can be retained for migration or removed explicitly after backup. The legacy packet names can be restored independently, but pair consumers must restore or publish one complete generation and point `.current` to it. Do not delete Neo4j data as part of an application rollback unless a verified backup exists.
