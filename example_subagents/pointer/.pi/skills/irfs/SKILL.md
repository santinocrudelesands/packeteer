---
name: irfs
description: Commits specific operational lessons as immutable IRFS outbox events at session end.
---

# Operational end-of-session memory

At the end of the one-prompt session, write each reusable operational lesson as a separate committed event in `expertise/irfs/outbox/`, then exit. The outbox is write-only: do not read it or depend on prior events. The host owns validation, `processed/` archives, `rejected/` reports, ingestion, and packet reconciliation. `IRFS.json` is legacy-only; do not write it for new sessions.

The extension injects the compact index from one resolved immutable packet snapshot. Use it to identify relevant procedure IDs, then read only the exact packet path provided by the extension for detailed guidance when useful. Snapshot files are read-only; never modify, replace, truncate, or delete them.

Never persist financial facts, findings, prices, metrics, forecasts, valuations, theses, recommendations, prior research reports, source contents, entity-specific observations, or conclusions. If there are no reusable operational lessons, create no event file.

## Error-first memory policy

Review the entire session, prioritizing **operational errors, failed attempts, recoveries, and concrete prevention improvements**. A distinct error or recovery must be recorded only when it adds meaningful new evidence: a new failure mode, recovery, lesson, or prevention. If an existing procedure already tells the agent exactly what to do and the candidate adds no meaningful detail, omit it rather than creating a mimic episode. Do not write routine success memories unless they establish a materially new operational rule. Before writing, compare the candidate with the exact immutable packet path provided by the extension. If there is no distinct error or materially new operational lesson, create no event file. Write one episode per distinct error or lesson; never combine unrelated errors. Before composing the JSON, explicitly enumerate every distinct error, recovery, lesson, and prevention rule identified in the session. The final episode count must reflect that enumeration: a session may produce zero, one, or many episodes. Never collapse multiple unrelated lessons into one episode merely because they occurred during the same task or share a broad theme. Combine items only when they have the same root cause, recovery, and prevention rule.

Each episode must include concrete, subject-independent details:

- `action_taken`: the specific process/tool action performed.
- `error_encountered`: the exact operational failure, or `none` when it worked.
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

## Commit protocol

Validate each complete event in memory. For every episode, generate a fresh UUID, use it both as `episode_id` and the final filename, write a hidden temporary file, flush it, then atomically rename it. Never edit or reuse a committed filename. The watcher ignores temporary files and reads only final `outbox/<episode_id>.json` files.

```python
import json, os, uuid
from datetime import datetime, timezone
from pathlib import Path

# Build one `episode` object matching the schema above.
episode_id = str(uuid.uuid4())
episode["episode_id"] = episode_id
episode["recorded_at"] = datetime.now(timezone.utc).isoformat()
event = {"schema_version": 2, "subagent_name": "AGENT_DIRECTORY_NAME", "episode": episode}
outbox = Path("expertise/irfs/outbox")
temporary = outbox / f".{episode_id}.json.tmp"
final = outbox / f"{episode_id}.json"
with temporary.open("x", encoding="utf-8") as file:
    json.dump(event, file, indent=2)
    file.write("\n")
    file.flush()
    os.fsync(file.fileno())
os.replace(temporary, final)
directory_fd = os.open(outbox, os.O_RDONLY)
try:
    os.fsync(directory_fd)
finally:
    os.close(directory_fd)
```

If there is no qualifying lesson, create no event. Never read or modify `outbox/`, `processed/`, or `rejected/` entries, and never write to `packet.json`. During migration, leave any existing `IRFS.json` untouched; the host safely ingests its valid entries independently.
