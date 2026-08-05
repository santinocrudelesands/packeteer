# Packeteer

Packeteer runs an isolated Pi testing subagent and records its session lessons in an IRFS file. Memory Foundry watches IRFS changes and forwards them through Graphiti to Neo4j Aura.

## Project layout

```text
Example_Subagent/                 Isolated subagent workspace
├── expertise/irfs/IRFS.json      Session-learning record
├── expertise/packet/packet.json  Example packet data
├── .pi/skills/irfs/              End-of-session IRFS skill
└── .pi/extensions/gondolin/      Gondolin VM extension

Memory_Foundry/                   IRFS → Graphiti → Neo4j watcher/monitor
Packeteer_Subagent/                Separate packet-reconciliation agent
scripts/packeteer-tester.sh       Launches the isolated tester
scripts/packeteer-reconcile.sh    Starts the automatic full pipeline
```

## Run the isolated tester

From the project root:

```bash
./scripts/packeteer-tester.sh
```

The tester mounts only `Example_Subagent` as `/workspace`, disables global context files and skills, loads only the local IRFS skill, and exits after completing its first prompt and updating `expertise/irfs/IRFS.json`.

## Run Memory Foundry

Neo4j and model credentials belong in the untracked file `Memory_Foundry/.env`. Start from the template:

```bash
cd Memory_Foundry
cp .env.example .env
```

Configure:

```env
NEO4J_URI=neo4j+s://your-aura-instance.databases.neo4j.io
NEO4J_USER=neo4j
NEO4J_PASSWORD=your-password
NEO4J_DATABASE=your-aura-database-name

# LLM extraction and reranking
OPENAI_API_KEY=your-llm-key
OPENAI_BASE_URL=https://your-provider/v1
OPENAI_MODEL=your-model
OPENAI_SMALL_MODEL=your-small-model

# Separate OpenAI-compatible embedding provider
EMBEDDING_API_KEY=your-embedding-key
EMBEDDING_BASE_URL=http://localhost:11434/v1
EMBEDDING_MODEL=nomic-embed-text:latest
EMBEDDING_DIM=768

IRFS_DIR=/workspace/irfs
```

Install and run locally using the direct IRFS path on macOS:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
set -a; source .env; set +a
export IRFS_DIR="$(cd ../Example_Subagent/expertise/irfs && pwd)"
python watcher.py
```

For a Linux/Gondolin runtime, use the read-only bind mount helper:

```bash
./scripts/mount-irfs.sh
```

For the automatic full pipeline, run from the project root:

```bash
./scripts/packeteer-reconcile.sh
```

This starts the IRFS watcher and Neo4j monitor together. When `IRFS.json` changes, Graphiti updates Neo4j and the monitor automatically launches the separate Packeteer agent to update `packet.json`.

## Security

- Never commit `.env`, credentials, or private keys.
- The tester is isolated to the mounted `Example_Subagent` workspace, but review extensions before running them.
- Keep Ollama and Neo4j private; prefer SSH tunnels for remote Ollama access.
