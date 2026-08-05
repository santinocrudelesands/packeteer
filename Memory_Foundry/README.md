# Memory Foundry

Memory Foundry watches the IRFS record produced by `Example_Subagent` and sends each changed JSON document to Graphiti. Graphiti stores the extracted memories in Neo4j.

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

## Bind mount

For a Linux/Gondolin runtime, mount the IRFS directory at `/workspace/irfs`:

```bash
./scripts/mount-irfs.sh
```

The watcher reads the mounted directory when `IRFS_DIR=/workspace/irfs` is set. Docker users can use the equivalent read-only bind mount:

```yaml
volumes:
  - ../Example_Subagent/expertise/irfs:/workspace/irfs:ro
```

The Graphiti package is installed in `.venv`, but the first successful IRFS forwarding requires reachable Neo4j credentials and a configured Graphiti LLM/embedding provider.
