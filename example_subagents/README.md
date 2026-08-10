# Example financial research subagents

Each subdirectory is a self-contained **template** Gondolin workspace containing only `.pi/` and `expertise/`. Add or remove subagent directories freely; the watcher, reconciler, and launcher discover them from the filesystem. Each launch copies its template to a disposable `.runtime/` directory, which alone is mounted as `/workspace`. The corresponding staged `database/<agent-name>/` directory is mounted as writable `/output`. Only files written to `/output` are promoted to `database/<agent-name>/<run-id>/`; the temporary workspace, scripts, downloads, and caches are deleted.

A valid research subagent directory must contain:

- `.pi/agents/research-system.md`
- `.pi/extensions/gondolin/`
- `.pi/skills/irfs/`
- `expertise/irfs/outbox/` (write-only committed event files)
- `expertise/irfs/processed/` and `rejected/` (host-owned archives and rejection reports)
- optional `expertise/irfs/IRFS.json` (legacy migration inbox when migrating older workspaces)
- `expertise/packet/packet.json` (read-only complete operational memory)
- `expertise/packet/packet-index.json` (read-only compact startup summary)

The `subagent_name` in all JSON files must match the directory name. Financial research is ephemeral; only subject-independent operational process lessons may be written to the outbox or operational-only packet. Each episode is wrapped as one schema-version-2 event, written to a hidden `.json.tmp` file, flushed, atomically renamed to `outbox/<episode_id>.json`, and committed by fsyncing the outbox directory; only that final name is ready. Agents never modify committed files. The host validates events independently, leaves invalid sources in place with JSON reports under `rejected/`, and moves only graph-confirmed events to `processed/`.

The local `packet-index` Pi extension loads `packet-index.json` during session startup and appends it to the agent system prompt; the subagent can read `packet.json` for detailed guidance when needed. Within the disposable Gondolin workspace, IRFS is write-only, packet is read-only, and only its staged output directory is writable at `/output`; the host watcher and reconciler own all reads and packet rewrites. At session end, the launcher atomically transfers only newly finalized IRFS event JSON files to the canonical template `expertise/irfs/outbox/`, so the existing watcher and reconciliation flow continue unchanged. After every yfinance promotion, the host atomically writes `run-manifest.json` with the exact primary Pi argument vector, run/evaluation IDs, primary exit status, promotion time, and promoted-file metadata. It then copies the promoted evidence into a fresh disposable Gondolin workspace and launches the yfinance mirror Pi agent—even after a nonzero primary exit—to derive criteria from that run's request and inspect only the read-only snapshot. The primary workspace and durable run directory are not mounted. The host validates and immutably commits its quantitative judgment to `evaluations/<evaluation-id>.json`; a failed judgment emits one generic reusable v3 operational process lesson with mirror provenance through the canonical yfinance outbox. There is no permanent yfinance output contract or required filename.
 Existing `IRFS.json` files need no manual conversion: valid legacy entries are independently queued and only confirmed entries are removed, while invalid or unprocessed entries remain.

Launch one from the repository root:

```bash
bash scripts/research-agent.sh <agent-name> "<request>"
```

The launcher uses a disposable copy of that directory as the sole Gondolin `/workspace`, disables global context/skills, and loads only its local prompt, IRFS skill, and extension. Install extension dependencies in the selected agent template’s `.pi/extensions/gondolin` directory when needed. Memory Foundry remains outside all research workspaces.
