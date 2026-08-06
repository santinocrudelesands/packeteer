# Memory Foundry: ten-agent operational memory

Memory Foundry runs outside every Gondolin research workspace. One host watcher discovers `../example_subagents/*/expertise/irfs/IRFS.json`, validates that `subagent_name` equals the containing directory, and forwards each accepted operational episode to Graphiti/Neo4j under `group_id=operational-memory-<agent>`.

Financial research is ephemeral. IRFS, Neo4j operational namespaces, and packets must never contain financial facts, findings, prices, metrics, forecasts, valuations, theses, recommendations, prior research reports, source contents, or research conclusions. SQLite is transport/runtime state only and receives a payload only after deterministic validation. Prompting is only defense in depth.

### Operational procedure firewall

The persisted `procedure` must exactly equal one of:

- `Cross-check sources before drafting`
- `Prefer primary sources`
- `Record source dates`
- `Separate observations from assumptions`
- `Validate output format before saving`
- `Use a fallback source when the primary source is unavailable`
- `Stop when required evidence is unavailable`
- `Deduplicate source results`
- `Retry after N seconds`, where N is 1–3600

Arbitrary prose and paraphrases are rejected before queue insertion. The watcher error prints the allowed choices without echoing rejected content, so the reason and correction are visible without persisting possible financial text.

## Flow and isolation

```text
example_subagents/<agent>/expertise/irfs/IRFS.json (read-only to host watcher)
  -> schema/identity/firewall -> SQLite queue -> Graphiti group operational-memory-<agent>
  -> host Neo4j monitor -> only that group's bounded report
  -> Gondolin reconciler cwd example_subagents/<agent>/expertise/packet
  -> packet.json (schema/firewall validated; invalid writes rolled back)
```

The host queue is `Memory_Foundry/.ingestion-queue.sqlite3` (untracked). It uses transactions and WAL and stores only validated operational payloads plus transport metadata. Jobs expose `pending`, `in_flight`, `completed`, and `failed` states; failed and crash-interrupted jobs retry. Stable SQLite job keys suppress duplicate queue submissions. New episodes intentionally let Graphiti generate its own UUID because Graphiti 0.12 treats a supplied UUID as an existing-episode lookup; an ambiguous post-submit failure may require manual duplicate review. Same-agent jobs preserve order. `IRFS_INGEST_WORKERS` bounds total Graphiti concurrency and defaults to `1` to protect Neo4j threads.

Completed rows are retained for 90 days by default, then deleted on queue startup or a later completion. SQLite reuses the freed pages. Configure `INGESTION_COMPLETED_RETENTION_DAYS`; `0` disables pruning. Pending, in-flight, and failed rows are never pruned.

The Neo4j cursor commits only after every affected packet reconciliation succeeds. Reconciler environments omit `NEO4J_*`, and each reconciler sees only its own packet directory and report.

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
scripts/ingestion-status.sh             # queue status; no credentials required
```

The status output lists counts and each job's agent, source IRFS file, attempts, and last error. The equivalent direct command is `python3 Memory_Foundry/watcher.py --status`.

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

Credentials belong only in untracked `Memory_Foundry/.env`. Configure `INGESTION_QUEUE_FILE`, `IRFS_INGEST_WORKERS` (default `1`), `IRFS_RETRY_SECONDS`, and `INGESTION_COMPLETED_RETENTION_DAYS` (default `90`) only when overriding defaults. Runtime state files are untracked and must be on durable storage in production.
