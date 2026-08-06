# Example financial research subagents

Each subdirectory is a self-contained Gondolin workspace containing only `.pi/` and `expertise/`. Add or remove subagent directories freely; the watcher, reconciler, and launcher discover them from the filesystem.

A valid research subagent directory must contain:

- `.pi/agents/research-system.md`
- `.pi/extensions/gondolin/`
- `.pi/skills/irfs/`
- `expertise/irfs/IRFS.json`
- `expertise/packet/packet.json`

The `subagent_name` in both JSON files must match the directory name. Financial research is ephemeral; only subject-independent operational process lessons may be written to the IRFS or operational-only packet.

Launch one from the repository root:

```bash
bash scripts/research-agent.sh <agent-name> "<request>"
```

The launcher uses that directory as the sole Gondolin `/workspace`, disables global context/skills, and loads only its local prompt, IRFS skill, and extension. Install extension dependencies in the selected agent’s `.pi/extensions/gondolin` directory when needed. Memory Foundry remains outside all research workspaces.
