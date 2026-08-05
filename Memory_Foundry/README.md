# Memory Foundry

Memory Foundry watches the IRFS record produced by `Example_Subagent` and sends each changed JSON document to Graphiti. Graphiti stores the extracted memories in Neo4j.

It also provides the reverse path: `packeteer_monitor.py` polls Neo4j, identifies changed graph records, and launches a fresh, isolated `packeteer` agent. That agent is mounted only on `Example_Subagent/expertise/packet` and can update only `packet.json`; the monitor supplies a bounded read-only change report.

The IRFS source is:

```text
../Example_Subagent/expertise/irfs/IRFS.json
```

## Credentials required

Copy `.env.example` to `.env` and provide Neo4j credentials and the Aura database name before starting the watcher. The watcher supports separate OpenAI-compatible providers: `OPENAI_API_KEY`/`OPENAI_BASE_URL` for extraction and reranking, and `EMBEDDING_API_KEY`/`EMBEDDING_BASE_URL` for embeddings. Set the embedding model and vector dimension to match your provider. No credentials are committed to this workspace.

## Run locally

```bash
cd Memory_Foundry
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
set -a; . ./.env; set +a
python3 watcher.py
```

## Run the reverse Neo4j → packet sync

From the project root, after configuring `.env` and installing requirements:

```bash
./scripts/packeteer-reconcile.sh
```

This is now the automatic entry point: it starts both the IRFS → Graphiti watcher and the Neo4j monitor. When an Example_Subagent session changes IRFS, the watcher writes Graphiti/Neo4j and the monitor launches the separate Packeteer agent automatically. Stopping the command stops both processes.

Use `--once` for one monitor cycle. Set `PACKETEER_POLL_SECONDS` to change the interval. The monitor keeps its change cursor in the untracked `.packeteer-cursor.json`. It never gives the agent Neo4j write access; only the packet projection is writable.

The packet schema separates semantic current state, episodic updates, and procedural lessons, with confidence, freshness, provenance, and supersession fields. This follows the CoALA memory taxonomy and Graphiti's temporal/entity-oriented model. Research references and reconciliation rules live in `Packeteer_Subagent/.pi/skills/packeteer/SKILL.md`.

## Bind mount

For a Linux/Gondolin runtime, mount the IRFS directory at `/workspace/irfs`:

```bash
./scripts/mount-irfs.sh
```

The watcher persists successfully forwarded content digests in the untracked `Memory_Foundry/.irfs-forwarded-digests.json`. This prevents duplicate Graphiti episodes across watchdog events and watcher restarts. Set `IRFS_FORWARDED_DIGESTS_FILE` to place this state elsewhere. Docker users should give the watcher a writable state directory even when the IRFS bind mount is read-only.

The watcher reads the mounted directory when `IRFS_DIR=/workspace/irfs` is set. Docker users can use the equivalent read-only bind mount:

```yaml
volumes:
  - ../Example_Subagent/expertise/irfs:/workspace/irfs:ro
```

The Graphiti package is installed in `.venv`, but the first successful IRFS forwarding requires reachable Neo4j credentials and a configured Graphiti LLM/embedding provider.
