---
name: irfs
description: Writes specific operational lessons to the write-only IRFS inbox at session end.
---

# Operational end-of-session memory

At the end of the one-prompt session, write reusable operational lessons to `expertise/irfs/IRFS.json`, then exit. IRFS is a write-only inbox: do not read it, inspect it, or depend on its previous contents. The host watcher and packet reconciler own reading, validation, ingestion, and clearing it.

`expertise/packet/packet.json` is read-only. You may read it for prior operational guidance, but never modify, replace, truncate, or delete it.

Never persist financial facts, findings, prices, metrics, forecasts, valuations, theses, recommendations, prior research reports, source contents, entity-specific observations, or conclusions. If there are no reusable operational lessons, write a valid empty episode array.

## Capture every distinct lesson

Review the entire session and enumerate **each distinct operational error, recovery, validation step, source-selection lesson, or workflow improvement**. Write one episode per distinct lesson or error; do not combine unrelated errors and do not write a generic summary. A single session may produce multiple episodes.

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
