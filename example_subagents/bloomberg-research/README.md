# Bloomberg Research Agent

Prime Agent + RLM research coordinator for Bloomberg.com coverage. It runs inside Gondolin and uses independent child researchers for article discovery and verification.

```bash
bash scripts/prime-research-agent.sh bloomberg-research "What has Bloomberg reported recently about ...?"
```

The agent does not bypass Bloomberg paywalls or authentication. It reports blocked or unverifiable sources explicitly.
