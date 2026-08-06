#!/usr/bin/env python3
"""Generate isolated packet.json files from deterministic operational memory."""

import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

AGENTS_ROOT = Path(os.getenv("SUBAGENTS_ROOT", ROOT / "example_subagents"))
GROUP_PREFIX = "operational-memory-"
DEFAULT_INTERVAL = int(os.getenv("PACKETEER_POLL_SECONDS", "30"))
PACKET_KEYS = {"schema_version", "subagent_name", "memory_policy", "procedures", "sync"}
PROCEDURE_KEYS = {"id", "category", "procedure", "result"}
SYNC_KEYS = {"last_observed_at", "status", "evidence_ids"}

PACKET_QUERY = """
MATCH (a:Agent {slug: $agent_slug})-[:RECORDED]->(e:OperationalEpisode)
      -[:OBSERVED_PROCEDURE]->(p:Procedure)
WHERE e.group_id = $group_id
  AND e.agent_slug = $agent_slug
  AND p.allowed = true
RETURN e.episode_id AS episode_id, e.category AS category, e.result AS result,
       e.recorded_at AS recorded_at, p.text AS procedure
ORDER BY e.recorded_at, e.episode_id
"""


def known_agents(root=AGENTS_ROOT):
    root = Path(root)
    return sorted(path.name for path in root.iterdir()
                  if (path / "expertise" / "packet" / "packet.json").is_file())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def valid_machine_id(value):
    from watcher import valid_uuid
    return valid_uuid(value) or (isinstance(value, str) and len(value) == 64
                                 and all(char in "0123456789abcdef" for char in value))


def validate_packet(path, agent):
    """Reject schema drift, cross-agent writes, and non-operational content."""
    from watcher import CATEGORIES, RESULTS, valid_procedure

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != PACKET_KEYS or data.get("schema_version") != 1:
        raise ValueError("packet must use the closed operational schema")
    if data.get("subagent_name") != agent or data.get("memory_policy") != "operational-only":
        raise ValueError("packet identity or memory policy mismatch")
    if not isinstance(data.get("procedures"), list) or not isinstance(data.get("sync"), dict) or set(data["sync"]) != SYNC_KEYS:
        raise ValueError("invalid packet procedures or sync shape")
    if data["sync"]["status"] not in {"never-reconciled", "reconciled", "unchanged", "rejected"}:
        raise ValueError("invalid packet sync status")
    observed_at = data["sync"]["last_observed_at"]
    if observed_at is not None:
        try:
            if datetime.fromisoformat(observed_at.replace("Z", "+00:00")).tzinfo is None:
                raise ValueError
        except (ValueError, AttributeError) as error:
            raise ValueError("packet observation time must be an ISO-8601 timestamp with timezone") from error
    if not isinstance(data["sync"]["evidence_ids"], list) or any(
            not valid_machine_id(value) for value in data["sync"]["evidence_ids"]):
        raise ValueError("packet evidence_ids must be UUIDs or SHA-256 digests")
    for item in data["procedures"]:
        if not isinstance(item, dict) or set(item) != PROCEDURE_KEYS:
            raise ValueError("invalid operational procedure shape")
        if item["category"] not in CATEGORIES or item["result"] not in RESULTS:
            raise ValueError("invalid operational procedure category or result")
        if not valid_machine_id(item["id"]) or not valid_procedure(item["procedure"]):
            raise ValueError("financial-memory firewall rejected packet content")
    return data


def _timestamp(value):
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def packet_from_rows(agent, rows):
    """Build a packet using only rows reached through the target Agent."""
    procedures = {}
    observed = []
    for row in rows:
        item = {key: row[key] for key in ("category", "procedure", "result")}
        identifier = digest(item)
        procedures[identifier] = {"id": identifier, **item}
        observed.append(_timestamp(row["recorded_at"]))
    items = sorted(procedures.values(), key=lambda item: (item["category"], item["procedure"], item["result"]))
    return {
        "schema_version": 1,
        "subagent_name": agent,
        "memory_policy": "operational-only",
        "procedures": items,
        "sync": {
            "last_observed_at": observed[-1] if observed else None,
            "status": "reconciled" if items else "unchanged",
            "evidence_ids": [item["id"] for item in items],
        },
    }


def reconcile_agent(driver, agent, root=AGENTS_ROOT):
    group_id = GROUP_PREFIX + agent
    database = os.getenv("NEO4J_DATABASE", "neo4j")
    with driver.session(database=database) as session:
        rows = session.run(PACKET_QUERY, agent_slug=agent, group_id=group_id).data()
    packet = Path(root) / agent / "expertise" / "packet" / "packet.json"
    data = packet_from_rows(agent, rows)
    temporary = packet.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    try:
        validate_packet(temporary, agent)
        temporary.replace(packet)
    finally:
        temporary.unlink(missing_ok=True)
    return data


def reconcile_once(driver, root=AGENTS_ROOT):
    return {agent: reconcile_agent(driver, agent, root) for agent in known_agents(root)}


def main():
    from neo4j import GraphDatabase

    missing = [key for key in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASSWORD") if not os.getenv(key)]
    if missing:
        raise SystemExit("Missing environment variables: " + ", ".join(missing))
    driver = GraphDatabase.driver(os.environ["NEO4J_URI"], auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]))
    try:
        while True:
            reconcile_once(driver)
            if "--once" in sys.argv:
                break
            time.sleep(DEFAULT_INTERVAL)
    finally:
        driver.close()


if __name__ == "__main__":
    main()
