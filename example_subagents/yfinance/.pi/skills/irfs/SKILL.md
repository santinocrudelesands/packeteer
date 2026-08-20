---
name: irfs
description: Commits specific operational lessons as immutable IRFS outbox events at session end.
---

# Operational end-of-session memory

At the end of the one-prompt session, record each reusable operational lesson with the `record_irfs_episode` tool, then exit. Do not write IRFS JSON manually. The outbox is write-only: do not read it or depend on prior events. The host owns validation, `processed/` archives, `rejected/` reports, ingestion, and packet reconciliation. `IRFS.json` is legacy-only; do not write it for new sessions.

The extension injects the compact index from one resolved immutable packet snapshot. Use it to identify relevant procedure IDs, then read only the exact packet path provided by the extension for detailed guidance when useful. Snapshot files are read-only; never modify, replace, truncate, or delete them.

Never persist financial facts, findings, prices, metrics, forecasts, valuations, theses, recommendations, prior research reports, source contents, entity-specific observations, or conclusions. If there are no reusable operational lessons, create no event file.

## Error-first memory policy

Review the entire session and keep an explicit running count of operational errors: failed commands, incorrect assumptions, malformed data, broken code, tool failures, recoveries, and verification failures. At session end, report the final error count in the response.

Record every meaningful error and recovery in IRFS, including repeated errors when they reveal a separate occurrence or consequence. Do not silently collapse the task history into a success summary. One episode should correspond to one error or recovery; never combine unrelated errors. Routine successes do not need episodes unless they establish a materially new operational rule. Before writing, compare candidates with the exact immutable packet path provided by the extension, but do not omit a real task error merely because a similar procedure already exists. If no operational error occurred, create no event file.

Each episode must include concrete, subject-independent details:

- `action_taken`: the specific process/tool action performed.
- `error_encountered`: the exact operational failure, including the command, tool, or data condition when known; use `none` only when recording a recovery or lesson without a new failure.
- `lesson`: the reusable process rule.
- `prevention`: the concrete future check or improvement.

Write one immutable file per episode using exactly this event schema:

```json
{
  "schema_version": 2,
  "subagent_name": "the containing agent directory name",
  "episode": {
    "episode_id": "machine-generated UUID",
    "recorded_at": "UTC ISO-8601 timestamp",
    "category": "workflow | tooling | source-selection | verification | error-recovery | coordination",
    "procedure": {
      "name": "short operational procedure name",
      "definition": "what the procedure accomplishes",
      "applies_when": ["when to use it"],
      "avoid_when": ["when not to use it"],
      "steps": ["concrete operational step"]
    },
    "result": "worked | failed | mixed | unknown",
    "action_taken": "specific operational action",
    "error_encountered": "specific operational error or none",
    "lesson": "specific reusable process lesson",
    "prevention": "specific future check or improvement"
  }
}
```

Procedures are agent-authored and should be rich, reusable, and subject-independent. Use a concise name, a clear definition, concrete applicability and avoidance conditions, and ordered operational steps. Do not include URLs, secrets, credentials, financial terms, research findings, or recommendations in any procedure field. The host validates the operational-only firewall and rejects invalid procedure shapes. Do not put multiple unrelated procedures into one object.

## Recording protocol

Call `record_irfs_episode` once for each qualifying episode. Supply only the episode fields described above. The tool generates the schema version, agent identity, UUID, timestamp, and performs the atomic outbox commit. Do not provide a path, write IRFS files manually, or call the tool for routine successes. The host still validates every committed event.
