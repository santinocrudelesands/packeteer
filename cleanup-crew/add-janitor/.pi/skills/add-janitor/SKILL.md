---
name: add-janitor
description: Connects existing operational Procedure memories to agents that would clearly benefit from them by creating provenance-marked synthetic OperationalEpisode nodes in Neo4j. Use when distributing useful procedure memories across compatible agents.
---

# Add Janitor

## Inputs

- Read `/reference/agent-capabilities.json` only for agent names, tools, and skills.
- Read the Neo4j graph's `Agent`, `OperationalEpisode`, and allowed `Procedure` nodes.
- Use the graph's existing procedure text and relationships as the only memory source.

## Preset scripts

The repeatable helpers live outside `.pi` in `../../scripts/`. On a fresh VM, install the driver first:

```bash
sh ../../scripts/setup_runtime.sh
python3 ../../scripts/scan_add_candidates.py /reference/agent-capabilities.json > candidates.json
python3 ../../scripts/add_episodes.py reviewed-plan.json       # dry run
python3 ../../scripts/add_episodes.py reviewed-plan.json --apply
python3 ../../scripts/validate_additions.py
python3 ../../scripts/rollback_additions.py EPISODE_ID        # dry run
python3 ../../scripts/rollback_additions.py EPISODE_ID --apply
```

The scan is only a shortlist: lexical signals never replace the agent's semantic review. The Gondolin extension forwards only the four `NEO4J_*` variables into the VM; credentials must be exported on the host before launch. Plans use this shape:

```json
{"connections":[{"agent":"target-agent","procedure_key":"existing-key","source_episode_ids":["source-uuid"]}]}
```

## Procedure

1. Connect with `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, and optional `NEO4J_DATABASE`. Never print credentials.
2. Load and validate `/reference/agent-capabilities.json`. Every listed agent must have a unique name and non-empty `tools` and `skills` arrays.
3. Read allowed operational procedures and their existing episode/source IDs. Ignore disallowed, empty, financial, research-specific, or malformed procedures.
4. For each procedure, compare its operational requirements with each agent's declared tools and skills. Propose a target only when the procedure is directly useful to that agent's work. Tool or skill overlap alone is evidence for review, not automatic approval.
5. Do not add a target when the procedure is already connected to that agent, when the match is speculative, or when the procedure contains agent-specific facts or research conclusions.
6. For every approved target, create a synthetic episode with:
   - a deterministic UUID derived from `add-janitor`, target agent slug, and procedure key;
   - `agent_slug` equal to the target agent;
   - `group_id` equal to `operational-memory-<target agent>`;
   - the procedure's category and text-derived result `unknown`;
   - a current UTC `recorded_at` timestamp;
   - `origin: 'add-janitor'`;
   - `source_procedure_key` and `source_episode_ids` provenance properties.
7. In one transaction, `MATCH` the existing target `Agent` and existing `Procedure`, `MERGE` the synthetic `OperationalEpisode` by deterministic `episode_id`, set its synthetic metadata, and `MERGE` the `(:Agent)-[:RECORDED]->(:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(:Procedure)` relationships.
8. Never replace the Procedure text or key. Never overwrite a natural episode. If an existing episode has the deterministic ID but is not marked `origin: 'add-janitor'`, stop and report a collision.
9. Re-read every created episode and verify its target agent, group ID, origin, source key, and procedure relationship. Re-running the janitor must be idempotent.
10. Report proposed targets, created or unchanged synthetic episodes, skipped candidates, and validation failures. Do not claim a connection was added without post-write verification.

## Cypher shape

Use parameterized Cypher and a write transaction. The essential relationship shape is:

```text
(:Agent)-[:RECORDED]->(:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(:Procedure)
```

Synthetic episodes are additive annotations, not natural observations. Their provenance must make that distinction queryable.

## Safety

- Default to a dry-run proposal; require an explicit apply decision before mutation.
- Preserve existing episode IDs, timestamps, categories, and results.
- Do not modify IRFS files or packet files.
- Do not grant access to secrets or mount the full `example_subagents` tree; the capabilities catalog is the only external file provided to the Gondolin workspace.
