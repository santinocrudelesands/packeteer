# Memory Foundry: ten-agent operational memory

Memory Foundry runs outside every Gondolin research workspace. One host watcher discovers `../example_subagents/*/expertise/irfs/IRFS.json`, validates that `subagent_name` equals the containing directory, and forwards each accepted operational episode to Graphiti/Neo4j under `group_id=operational-memory:<agent>`.

Financial research is ephemeral. IRFS, Neo4j operational namespaces, and packets must never contain financial facts, findings, prices, metrics, forecasts, valuations, theses, recommendations, prior research reports, source contents, or research conclusions. The deterministic firewall accepts only a small closed vocabulary of operational procedures, UUID/SHA-256 identifiers, and timezone-aware timestamps; arbitrary prose never reaches Graphiti. Prompting is only defense in depth.

## Flow and isolation

```text
example_subagents/<agent>/expertise/irfs/IRFS.json (read-only to host watcher)
  -> schema/identity/firewall -> Graphiti group operational-memory:<agent>
  -> host Neo4j monitor -> only that group's bounded report
  -> Gondolin reconciler cwd example_subagents/<agent>/expertise/packet
  -> packet.json (schema/firewall validated; invalid writes rolled back)
```

The watcher atomically stores both completed digests and pending deliveries in one JSON file. Failed deliveries remain pending and retry without an IRFS edit; stable Graphiti UUIDs make crash retries idempotent. The Neo4j cursor is committed only after every affected reconciliation succeeds, so a crash or invalid packet is retried. Same-agent work serializes while different agents may run concurrently. Reconciler environments omit `NEO4J_*`, and each reconciler sees only its own packet directory and report.

## Install and launch

```bash
cd Memory_Foundry
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # use absolute SUBAGENTS_ROOT/state paths
cd ..
./scripts/packeteer-reconcile.sh        # both directions
./scripts/packeteer-reconcile.sh --once # one Neo4j routing cycle
```

Launch any isolated researcher separately:

```bash
bash scripts/research-agent.sh equity-fundamentals "<request>"
```

Valid names are listed in `example_subagents/README.md`.

On Linux, `Memory_Foundry/scripts/mount-irfs.sh` bind-mounts only the ten `IRFS.json` files read-only under `/workspace/example_subagents`. Set `SUBAGENTS_ROOT` to that path. In Docker, use one equivalent file mount per agent rather than mounting `.pi` or packet directories:

```yaml
volumes:
  - ../example_subagents/equity-fundamentals/expertise/irfs/IRFS.json:/workspace/example_subagents/equity-fundamentals/expertise/irfs/IRFS.json:ro
  # repeat for the other nine agent slugs
```

The packet reverse path needs writable host packet directories, so run it on the host as the provided launch script does; do not make the full agent tree writable inside a shared service/container.

## Tests

No live model or database is needed:

```bash
python3 -m unittest discover -s Memory_Foundry/tests -v
```

Credentials belong only in untracked `Memory_Foundry/.env`. Runtime state files are untracked and must be on durable storage in production.
