---
name: irfs
description: Records reusable operational process lessons in expertise/irfs/IRFS.json at session end.
---

# Operational end-of-session memory

After completing the user’s prompt, update `expertise/irfs/IRFS.json` and then exit. This file is operational process memory only. Financial research is ephemeral and belongs only in the current response.

Never persist financial facts, findings, prices, metrics, forecasts, valuations, theses, recommendations, prior research reports, source contents, entity-specific observations, or conclusions in IRFS, `packet.json`, or any other memory. Do not summarize the research. Record only reusable, subject-independent workflow, tooling, source-selection, verification, error-recovery, or coordination procedures. If there is no such lesson, leave `episodes` unchanged.

Use exactly this closed schema:

```json
{
  "schema_version": 1,
  "subagent_name": "the containing agent directory name",
  "episodes": [
    {
      "episode_id": "machine-generated UUID",
      "recorded_at": "UTC ISO-8601 timestamp",
      "category": "workflow | tooling | source-selection | verification | error-recovery | coordination",
      "procedure": "one exact allowlisted procedure below",
      "result": "worked | failed | mixed | unknown"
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

Do not invent or paraphrase a procedure. This closed vocabulary is the deterministic firewall.

Preserve valid existing episodes, deduplicate by `episode_id`, and keep entries concise. Never include secrets, credentials, URLs, numerical research observations, or extra fields. The host applies a deterministic financial-memory firewall and rejects non-operational entries.

Write IRFS atomically: save the complete JSON to a temporary file in `expertise/irfs/`, validate it, then rename it to `IRFS.json`. Never leave a partially written IRFS file for the host watcher to read.
