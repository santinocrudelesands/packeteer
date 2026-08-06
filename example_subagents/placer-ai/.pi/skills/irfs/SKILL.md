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
      "procedure": "one exact allowlisted procedure below",
      "result": "worked | failed | mixed | unknown",
      "action_taken": "specific operational action",
      "error_encountered": "specific operational error or none",
      "lesson": "specific reusable process lesson",
      "prevention": "specific future check or improvement"
    }
  ]
}
```

Allowed `procedure` values are exactly:

- `Cross-check sources before drafting`
- `Prefer primary sources`
- `Record source dates`
- `Separate observations from assumptions`
- `Validate output format before saving`
- `Use a fallback source when the primary source is unavailable`
- `Stop when required evidence is unavailable`
- `Deduplicate source results`
- `Retry after N seconds`, where N is an integer from 1 through 3600

Do not invent or paraphrase a procedure. Keep details operational, subject-independent, and free of URLs, secrets, credentials, financial terms, or research observations. Do not put multiple unrelated errors into one field or episode.

Validate the complete JSON in memory against these instructions, then write directly to `expertise/irfs/IRFS.json`. This workspace permits writes only to that exact file: do not create temporary files, backups, or alternate filenames in `expertise/irfs/`. Since IRFS is write-only, never read the existing file. Never write to `packet.json`.
