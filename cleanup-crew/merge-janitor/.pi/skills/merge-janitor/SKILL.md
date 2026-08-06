---
name: merge-janitor
description: Safely identifies and merges semantically equivalent operational Procedure nodes in Neo4j while preserving episode relationships and provenance. Use when cleaning duplicate or near-duplicate procedure memories in the Packeteer graph.
---

# Merge Janitor

## Scope

Maintain only the graph shape:

```text
(:Agent)-[:RECORDED]->(:OperationalEpisode)-[:OBSERVED_PROCEDURE]->(:Procedure)
```

A `Procedure` is eligible only when it is operational guidance. Never merge financial facts, research findings, source contents, forecasts, valuations, theses, recommendations, or conclusions.

## Preset scripts

The executable helpers live outside `.pi` in `../../scripts/`. On a fresh VM, install the driver first:

```bash
sh ../../scripts/setup_runtime.sh
python3 ../../scripts/scan_procedures.py > candidates.json
python3 ../../scripts/merge_procedures.py merge-plan.json       # dry run
python3 ../../scripts/merge_procedures.py merge-plan.json --apply
python3 ../../scripts/validate_graph.py
```

Use the scripts for repeatable reads, transactions, and validation. The agent remains responsible for semantic equivalence and for producing the reviewed merge plan. The Gondolin extension forwards only the four `NEO4J_*` variables into the VM; credentials must be exported on the host before launch. Neo4j credentials must be available through environment variables, and the Python `neo4j` driver is required.

## Procedure

1. Connect using the configured `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, and optional `NEO4J_DATABASE` environment variables. Do not print credentials.
2. Inspect the `Procedure` catalog and collect each node's `procedure_key`, `text`, `category`, and `allowed` value, plus its incoming `OBSERVED_PROCEDURE` episode IDs. Consider only `allowed = true` nodes with non-empty text.
3. Generate a small set of plausible duplicate pairs using meaning, not substring matching. A pair must describe the same action, object, condition, and intended outcome. Do not compare every node blindly when a focused candidate query is available.
4. For each candidate, state internally:
   - original texts;
   - the shared operational meaning;
   - why neither procedure conflicts with the other;
   - one concise replacement procedure.
5. Reject the pair if either text is ambiguous, conditional in a different way, broader or narrower in a material way, contradictory, or not strictly operational. If no pair is clearly equivalent, leave the graph unchanged.
6. Normalize the replacement into one imperative sentence. Preserve the meaning of both inputs; do not add new policy. The replacement must satisfy the project's current procedure allowlist. If it does not, do not write it—report that the allowlist must be extended first.
7. Before writing, capture provenance for every source node: `procedure_key`, `text`, and all connected episode IDs. Never delete a source node before its episodes are reconnected.
8. In one Neo4j transaction:
   - choose one surviving `Procedure` node;
   - set its canonical `text`, recompute its lowercase hyphenated `procedure_key`, and retain `category: 'catalog'` and `allowed: true`;
   - `MERGE` every source episode's `OBSERVED_PROCEDURE` relationship to the survivor;
   - set a compact provenance property such as `merged_from` containing the retired keys and texts;
   - delete duplicate `OBSERVED_PROCEDURE` relationships and then delete retired duplicate nodes only after verifying they have no remaining relationships.
9. Re-read the survivor and all affected episode relationships. Confirm one canonical node remains, every episode formerly connected to a retired node points to it, and the unique `procedure_key` constraint is not violated.
10. Report what was examined, what was merged, the final procedure text/key, affected episode IDs, and skipped or failed candidates. Do not claim success without post-write verification.

## Example judgment

These can be equivalent if both are unconditional operational output rules:

- `Remember to not add nested jsons in output`
- `Always preserve a clean json output`

A suitable canonical sentence is:

`Always produce clean JSON output without nested sections.`

This sentence is illustrative; the current Memory Foundry allowlist must be extended to permit it before the janitor can persist it. Do not merge a rule about avoiding nested JSON with a rule about validating JSON syntax unless both explicitly require the same behavior.

## Safety checks

- Use read-only queries while building candidates.
- Require an explicit, unambiguous equivalence decision before mutation.
- Use parameterized Cypher; never interpolate procedure text into a query.
- Use transactions and keep a pre-write provenance record in the run report.
- Stop rather than guess when credentials, schema, constraints, relationships, or allowlist validation are unavailable.
- Do not alter `Agent`, `OperationalEpisode`, episode IDs, timestamps, or relationship ownership.
