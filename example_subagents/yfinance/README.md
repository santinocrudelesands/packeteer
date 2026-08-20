# yfinance universal example

The yfinance research agent supports both Packeteer harnesses through shared prompts, workspace, and packet data:

```bash
bash scripts/research-agent.sh yfinance "Research a market question and save the requested report."
bash scripts/prime-research-agent.sh yfinance "Research a market question and save /output/report.md."
```

Pi and Prime Agent runtime assets live under `adapters/`. The ticker configuration is available at `workspace/config/proxy_universe.txt`.
