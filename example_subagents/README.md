# Example financial research subagents

Each of the ten directories is a self-contained Gondolin workspace containing only `.pi/` and `expertise/`. Financial research is ephemeral; only subject-independent operational process lessons may be written to `expertise/irfs/IRFS.json` or the operational-only `expertise/packet/packet.json`.

Agents:

- `equity-fundamentals`
- `macro-economics`
- `credit-fixed-income`
- `quantitative-strategies`
- `technical-markets`
- `commodities-energy`
- `foreign-exchange`
- `digital-assets`
- `esg-sustainable-investing`
- `portfolio-risk`

Launch one from the repository root:

```bash
bash scripts/research-agent.sh <agent-name> "<request>"
```

The launcher uses that directory as the sole Gondolin `/workspace`, disables global context/skills, and loads only its local prompt, IRFS skill, and extension. Install extension dependencies in the selected agent’s `.pi/extensions/gondolin` directory when needed. Memory Foundry remains outside all research workspaces.
