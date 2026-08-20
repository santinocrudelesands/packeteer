# Financial Research universal example

This is one agent with two harness adapters:

```bash
bash scripts/research-agent.sh financial-research "Compare two companies using cited public sources."
bash scripts/prime-research-agent.sh financial-research "Compare two companies using cited public sources."
```

Shared research policy, prompts, roles, workspace, and packet data live at the agent root. Harness-specific runtime assets live under `adapters/pi/` and `adapters/prime-agent/`.
