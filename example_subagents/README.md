# Example financial research subagents

Each subdirectory is a self-contained Gondolin workspace containing only `.pi/` and `expertise/`. Add or remove subagent directories freely; the watcher, reconciler, and launcher discover them from the filesystem.

A valid research subagent directory must contain:

- `.pi/agents/research-system.md`
- `.pi/extensions/gondolin/`
- `.pi/skills/irfs/`
- `expertise/irfs/IRFS.json` (write-only inbox for the subagent; cleared after reconciliation)
- `expertise/packet/packet.json` (read-only complete operational memory)
- `expertise/packet/packet-index.json` (read-only compact startup summary)

The `subagent_name` in all JSON files must match the directory name. Financial research is ephemeral; only subject-independent operational process lessons may be written to the IRFS or operational-only packet. The local `packet-index` Pi extension loads `packet-index.json` during session startup and appends it to the agent system prompt; the subagent can read `packet.json` for detailed guidance when needed. The Gondolin workspace mounts IRFS as write-only and packet as read-only; the host watcher and reconciler own all reads and packet rewrites.

Launch one from the repository root:

```bash
bash scripts/research-agent.sh <agent-name> "<request>"
```

The launcher uses that directory as the sole Gondolin `/workspace`, disables global context/skills, and loads only its local prompt, IRFS skill, and extension. Install extension dependencies in the selected agent’s `.pi/extensions/gondolin` directory when needed. Memory Foundry remains outside all research workspaces.
