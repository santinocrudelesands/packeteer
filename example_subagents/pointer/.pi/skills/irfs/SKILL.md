---
name: irfs
description: Writes specific operational lessons to the write-only IRFS inbox at session end.
---

# Operational end-of-session memory

At the end of the one-prompt session, write reusable operational lessons to `expertise/irfs/IRFS.json`, then exit. IRFS is a write-only inbox: do not read it, inspect it, or depend on its previous contents. The host watcher and packet reconciler own reading, validation, ingestion, and clearing it.

`expertise/packet/packet-index.json` is the compact startup summary. Use it to identify relevant procedure IDs, then read `expertise/packet/packet.json` for detailed guidance when useful. Both files are read-only; never modify, replace, truncate, or delete them.

Never persist financial facts, findings, prices, metrics, forecasts, valuations, theses, recommendations, prior research reports, source contents, entity-specific observations, or conclusions. If there are no reusable operational lessons, write a valid empty episode array.

## Error-first memory policy

Review the entire session, prioritizing **operational errors, failed attempts, recoveries, and concrete prevention improvements**. A distinct error or recovery must be recorded only when it adds meaningful new evidence: a new failure mode, recovery, lesson, or prevention. If an existing procedure already tells the agent exactly what to do and the candidate adds no meaningful detail, omit it rather than creating a mimic episode. Do not write routine success memories unless they establish a materially new operational rule. Before writing, compare the candidate with `expertise/packet/packet.json`. If there is no distinct error or materially new operational lesson, write an empty episode array. Write one episode per distinct error or lesson; never combine unrelated errors. Before composing the JSON, explicitly enumerate every distinct error, recovery, lesson, and prevention rule identified in the session. The final episode count must reflect that enumeration: a session may produce zero, one, or many episodes. Never collapse multiple unrelated lessons into one episode merely because they occurred during the same task or share a broad theme. Combine items only when they have the same root cause, recovery, and prevention rule.

Each episode must include concrete, subject-independent details:

- `action_taken`: the specific process/tool action performed.
- `error_encountered`: the exact operational failure, or `none` when it worked.
- `lesson`: the reusable process rule.
- `prevention`: the concrete future check or improvement.

Use exactly this schema:

```json
{
  "schema_version": 2,
  "subagent_name": "the containing agent directory name",
  "episodes": [
    {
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
  ]
}
```

Procedures are agent-authored and should be rich, reusable, and subject-independent. Use a concise name, a clear definition, concrete applicability and avoidance conditions, and ordered operational steps. Do not include URLs, secrets, credentials, financial terms, research findings, or recommendations in any procedure field. The host validates the operational-only firewall and rejects invalid procedure shapes. Do not put multiple unrelated procedures into one object.

Validate the complete JSON in memory against these instructions, then write directly to `expertise/irfs/IRFS.json`. This workspace permits writes only to that exact file: do not create temporary files, backups, or alternate filenames in `expertise/irfs/`. Since IRFS is write-only, never read the existing file. Never write to `packet.json`.
