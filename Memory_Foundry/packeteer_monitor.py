#!/usr/bin/env python3
"""Generate isolated packet.json files from deterministic operational memory."""

import fcntl
import hashlib
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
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
INDEX_KEYS = {"schema_version", "subagent_name", "memory_policy", "procedures", "sync"}
INDEX_PROCEDURE_KEYS = {"id", "name", "summary", "applies_when", "avoid_when", "episode_count"}
PROCEDURE_KEYS = {"id", "name", "definition", "applies_when", "avoid_when", "steps", "episodes"}
EPISODE_KEYS = {
    "episode_id", "recorded_at", "category", "result", "action_taken", "error_encountered",
    "lesson", "prevention",
}
V3_EPISODE_KEYS = EPISODE_KEYS | {"provenance"}
PROVENANCE_KEYS = {"source", "writer", "run_id", "evaluation_id"}
SYNC_KEYS = {"last_observed_at", "status", "evidence_ids"}

PACKET_QUERY = """
MATCH (a:Agent {slug: $agent_slug})-[:RECORDED]->(e:OperationalEpisode)
      -[:OBSERVED_PROCEDURE]->(p:Procedure)
WHERE e.group_id = $group_id
  AND e.agent_slug = $agent_slug
  AND p.allowed = true
RETURN e.episode_id AS episode_id, e[$content_digest_property] AS content_digest,
       e.category AS category, e.result AS result,
       e.recorded_at AS recorded_at, e.action_taken AS action_taken,
       e.error_encountered AS error_encountered, e.lesson AS lesson,
       e.prevention AS prevention, e.provenance_source AS provenance_source,
       e.provenance_writer AS provenance_writer, e.provenance_run_id AS provenance_run_id,
       e.provenance_evaluation_id AS provenance_evaluation_id, p.name AS procedure_name,
       p.definition AS procedure_definition, p.applies_when AS procedure_applies_when,
       p.avoid_when AS procedure_avoid_when, p.steps AS procedure_steps
ORDER BY e.recorded_at, e.episode_id
"""


def agent_workspace(root, agent):
    """Return the agent's required Workspace directory."""
    return Path(root) / agent / "Workspace"


def known_agents(root=AGENTS_ROOT):
    root = Path(root)
    return sorted(path.name for path in root.iterdir()
                  if agent_workspace(root, path.name).joinpath("expertise", "packet", "packet.json").is_file())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def valid_machine_id(value):
    from watcher import valid_uuid
    return valid_uuid(value) or (isinstance(value, str) and len(value) == 64
                                 and all(char in "0123456789abcdef" for char in value))


def packet_index_from_packet(packet):
    """Build the compact startup projection from a validated full packet."""
    return {
        "schema_version": 1,
        "subagent_name": packet["subagent_name"],
        "memory_policy": packet["memory_policy"],
        "procedures": [
            {
                "id": procedure["id"],
                "name": procedure["name"],
                "summary": procedure["definition"],
                "applies_when": procedure["applies_when"],
                "avoid_when": procedure["avoid_when"],
                "episode_count": len(procedure["episodes"]),
            }
            for procedure in packet["procedures"]
        ],
        "sync": packet["sync"],
    }


def validate_packet_index(path, agent):
    """Validate the compact JSON projection shown to agents at startup."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != INDEX_KEYS or data.get("schema_version") != 1:
        raise ValueError("packet index must use the closed operational schema")
    if data.get("subagent_name") != agent or data.get("memory_policy") != "operational-only":
        raise ValueError("packet index identity or memory policy mismatch")
    if not isinstance(data["procedures"], list) or not isinstance(data["sync"], dict) or set(data["sync"]) != SYNC_KEYS:
        raise ValueError("invalid packet index procedures or sync shape")
    if data["sync"]["status"] not in {"never-reconciled", "reconciled", "unchanged", "rejected"}:
        raise ValueError("invalid packet index sync status")
    if not isinstance(data["sync"]["evidence_ids"], list) or any(
            not valid_machine_id(value) for value in data["sync"]["evidence_ids"]):
        raise ValueError("invalid packet index evidence ids")
    for procedure in data["procedures"]:
        if not isinstance(procedure, dict) or set(procedure) != INDEX_PROCEDURE_KEYS:
            raise ValueError("invalid packet index procedure shape")
        if not valid_machine_id(procedure["id"]):
            raise ValueError("invalid packet index procedure id")
        if not isinstance(procedure["summary"], str) or not procedure["summary"].strip():
            raise ValueError("packet index summaries must be non-empty strings")
        if not isinstance(procedure["episode_count"], int) or procedure["episode_count"] < 1:
            raise ValueError("packet index episode counts must be positive integers")
    return data


def validate_packet(path, agent):
    """Reject schema drift, cross-agent writes, and non-operational content."""
    from watcher import CATEGORIES, RESULTS, valid_procedure, valid_uuid

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    packet_version = data.get("schema_version") if isinstance(data, dict) else None
    if not isinstance(data, dict) or set(data) != PACKET_KEYS or packet_version not in {2, 3}:
        raise ValueError("packet must use the closed operational schema version 2 or 3")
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
    seen_episode_ids = set()
    for item in data["procedures"]:
        if not isinstance(item, dict) or set(item) != PROCEDURE_KEYS:
            raise ValueError("invalid operational procedure shape")
        procedure = {key: item[key] for key in ("name", "definition", "applies_when", "avoid_when", "steps")}
        if not valid_machine_id(item["id"]) or digest(procedure) != item["id"]:
            raise ValueError("invalid operational procedure id")
        if not valid_procedure(procedure):
            raise ValueError("financial-memory firewall rejected packet procedure")
        if not isinstance(item["episodes"], list) or not item["episodes"]:
            raise ValueError("each packet procedure must have episode evidence")
        for episode in item["episodes"]:
            if not isinstance(episode, dict) or (set(episode) != EPISODE_KEYS and set(episode) != V3_EPISODE_KEYS):
                raise ValueError("invalid packet episode evidence shape")
            is_v3_episode = set(episode) == V3_EPISODE_KEYS
            if packet_version == 2 and is_v3_episode:
                raise ValueError("packet version 2 cannot include provenance")
            if is_v3_episode:
                from watcher import validate_provenance
                validate_provenance(episode["provenance"])
            if not valid_uuid(episode["episode_id"]):
                raise ValueError("packet episode_id must be a UUID")
            if episode["episode_id"] in seen_episode_ids:
                raise ValueError("packet episode evidence must be unique")
            seen_episode_ids.add(episode["episode_id"])
            try:
                if datetime.fromisoformat(episode["recorded_at"].replace("Z", "+00:00")).tzinfo is None:
                    raise ValueError
            except (ValueError, AttributeError) as error:
                raise ValueError("packet episode time must be an ISO-8601 timestamp with timezone") from error
            if episode["category"] not in CATEGORIES or episode["result"] not in RESULTS:
                raise ValueError("invalid packet episode category or result")
            for field in ("action_taken", "error_encountered", "lesson", "prevention"):
                value = episode[field]
                if not isinstance(value, str) or not value.strip() or len(value) > 500:
                    raise ValueError(f"packet {field} must be a non-empty string of at most 500 characters")
                from watcher import FORBIDDEN_MEMORY_TERMS, URL_PATTERN
                if URL_PATTERN.search(value) or FORBIDDEN_MEMORY_TERMS.search(value):
                    raise ValueError("financial-memory firewall rejected packet content")
    evidence_ids = data["sync"]["evidence_ids"]
    if evidence_ids != sorted(seen_episode_ids):
        raise ValueError("packet evidence_ids must match episode evidence")
    return data


def _timestamp(value):
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def packet_from_rows(agent, rows):
    """Group reusable procedures while retaining every episode as evidence."""
    procedures = {}
    observed = []
    for row in rows:
        procedure_identity = {
            "name": row["procedure_name"],
            "definition": row["procedure_definition"],
            "applies_when": row["procedure_applies_when"],
            "avoid_when": row["procedure_avoid_when"],
            "steps": row["procedure_steps"],
        }
        identifier = digest(procedure_identity)
        procedure = procedures.setdefault(identifier, {"id": identifier, **procedure_identity, "episodes": []})
        procedure["episodes"].append({
            "episode_id": row["episode_id"],
            "recorded_at": _timestamp(row["recorded_at"]),
            "category": row["category"],
            "result": row["result"],
            "action_taken": row["action_taken"],
            "error_encountered": row["error_encountered"],
            "lesson": row["lesson"],
            "prevention": row["prevention"],
            **({"provenance": {
                "source": row["provenance_source"],
                "writer": row["provenance_writer"],
                "run_id": row["provenance_run_id"],
                "evaluation_id": row["provenance_evaluation_id"],
            }} if row.get("provenance_source") is not None else {}),
        })
        observed.append(_timestamp(row["recorded_at"]))
    items = sorted(procedures.values(), key=lambda item: (item["name"], item["definition"]))
    for item in items:
        item["episodes"].sort(key=lambda episode: (episode["recorded_at"], episode["episode_id"]))
    evidence_ids = sorted(
        episode["episode_id"] for item in items for episode in item["episodes"]
    )
    return {
        "schema_version": 3,
        "subagent_name": agent,
        "memory_policy": "operational-only",
        "procedures": items,
        "sync": {
            "last_observed_at": max(observed) if observed else None,
            "status": "reconciled" if items else "unchanged",
            "evidence_ids": evidence_ids,
        },
    }


def _episode_from_row(row):
    return {
        "episode_id": row["episode_id"],
        "recorded_at": _timestamp(row["recorded_at"]),
        "category": row["category"],
        "procedure": {
            "name": row["procedure_name"],
            "definition": row["procedure_definition"],
            "applies_when": row["procedure_applies_when"],
            "avoid_when": row["procedure_avoid_when"],
            "steps": row["procedure_steps"],
        },
        "result": row["result"],
        "action_taken": row["action_taken"],
        "error_encountered": row["error_encountered"],
        "lesson": row["lesson"],
        "prevention": row["prevention"],
    }


def _normalized_episode_digest(episode):
    """Canonicalize only the ISO timestamp representation for legacy graph rows."""
    normalized = dict(episode)
    timestamp = datetime.fromisoformat(normalized["recorded_at"].replace("Z", "+00:00"))
    normalized["recorded_at"] = timestamp.astimezone(timezone.utc).isoformat()
    return digest(normalized)


def _confirmed_digests(rows):
    """Prefer the original ingest digest; normalize time only for pre-digest rows."""
    confirmed = {}
    for row in rows:
        content_digest = row.get("content_digest")
        if content_digest is None:
            content_digest = ("legacy", _normalized_episode_digest(_episode_from_row(row)))
        elif not (isinstance(content_digest, str) and len(content_digest) == 64
                  and all(char in "0123456789abcdef" for char in content_digest)):
            continue
        confirmed[row["episode_id"]] = content_digest
    return confirmed


def _confirmed(episode, ingested):
    if ingested is None:
        return False
    if isinstance(ingested, dict):
        expected = ingested.get(episode.get("episode_id"))
        if isinstance(expected, tuple) and expected[:1] == ("legacy",):
            return expected[1] == _normalized_episode_digest(episode)
        return expected == digest(episode)
    return episode.get("episode_id") in set(ingested)  # Backward-compatible API.


def clear_irfs(agent, root=AGENTS_ROOT, ingested_episode_ids=None):
    """Remove only independently valid legacy episodes confirmed in the graph."""
    irfs = agent_workspace(root, agent) / "expertise" / "irfs" / "IRFS.json"
    try:
        data = json.loads(irfs.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if (not isinstance(data, dict) or set(data) != {"schema_version", "subagent_name", "episodes"}
            or data.get("schema_version") != 2 or data.get("subagent_name") != agent
            or not isinstance(data.get("episodes"), list)):
        return False
    from watcher import validate_episode
    remaining, removed = [], False
    for episode in data["episodes"]:
        try:
            validate_episode(episode)
        except (ValueError, TypeError):
            remaining.append(episode)  # Invalid material always remains for correction.
            continue
        if _confirmed(episode, ingested_episode_ids):
            removed = True
        else:
            remaining.append(episode)
    if not removed:
        return False
    updated = {**data, "episodes": remaining}
    temporary = irfs.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
    try:
        temporary.replace(irfs)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def archive_outbox(agent, root, ingested):
    """Archive committed events only when their complete content matches Neo4j."""
    from watcher import discover_outbox, validate_event

    archived = []
    for path in discover_outbox(root):
        try:
            if path.relative_to(Path(root)).parts[0] != agent:
                continue
            episode = validate_event(path, root)["episode"]
        except (OSError, json.JSONDecodeError, ValueError, TypeError):
            continue
        if not _confirmed(episode, ingested):
            continue
        processed = path.parent.parent / "processed"
        processed.mkdir(parents=True, exist_ok=True)
        destination = processed / path.name
        if destination.exists():
            if destination.read_bytes() == path.read_bytes():
                path.unlink()  # Exact, graph-confirmed duplicate is already archived.
            continue  # Never overwrite an immutable archive.
        path.replace(destination)
        archived.append(destination)
    return archived


def resolve_packet_snapshot(directory):
    """Resolve the current immutable generation once before reading either file."""
    return (Path(directory) / ".current").resolve(strict=True)


def publish_packet_snapshot(directory, agent, data):
    """Publish the packet pair through one atomically switched generation link."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    packet, index = directory / "packet.json", directory / "packet-index.json"
    generations, current = directory / ".packet-generations", directory / ".current"
    generations.mkdir(exist_ok=True)
    with (directory / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # A new workspace has no old pair to preserve; install its first
        # complete generation before exposing either stable name.
        if not packet.exists() or not index.exists():
            generation = generations / str(uuid.uuid4())
            generation.mkdir()
            (generation / "packet.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            (generation / "packet-index.json").write_text(
                json.dumps(packet_index_from_packet(data), indent=2) + "\n", encoding="utf-8")
            validate_packet(generation / "packet.json", agent)
            validate_packet_index(generation / "packet-index.json", agent)
            current_tmp = directory / f".current.{uuid.uuid4()}.tmp"
            current_tmp.symlink_to(generation.relative_to(directory))
            os.replace(current_tmp, current)
            for path, target in ((packet, ".current/packet.json"), (index, ".current/packet-index.json")):
                link = directory / f".{path.name}.{uuid.uuid4()}.tmp"
                link.symlink_to(target)
                os.replace(link, path)
            return
        # One-time migration keeps both old names on identical old bytes while
        # each stable indirection symlink is installed.
        expected_links = (os.readlink(packet) == ".current/packet.json" if packet.is_symlink() else False,
                          os.readlink(index) == ".current/packet-index.json" if index.is_symlink() else False)
        if expected_links != (True, True):
            old_data = validate_packet(packet, agent)
            validate_packet_index(index, agent)
            migration = generations / f"migration-{uuid.uuid4()}"
            migration.mkdir()
            (migration / "packet.json").write_bytes(packet.read_bytes())
            # The legacy names were never a coherent-pair contract. Derive the
            # migrated index from the validated packet rather than preserving a
            # pair that may already have crossed generations.
            (migration / "packet-index.json").write_text(
                json.dumps(packet_index_from_packet(old_data), indent=2) + "\n", encoding="utf-8")
            current_tmp = directory / f".current.{uuid.uuid4()}.tmp"
            current_tmp.symlink_to(migration.relative_to(directory))
            os.replace(current_tmp, current)
            for path, target in ((packet, ".current/packet.json"), (index, ".current/packet-index.json")):
                link = directory / f".{path.name}.{uuid.uuid4()}.tmp"
                link.symlink_to(target)
                os.replace(link, path)
        generation = generations / str(uuid.uuid4())
        generation.mkdir()
        (generation / "packet.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        index_data = packet_index_from_packet(data)
        (generation / "packet-index.json").write_text(json.dumps(index_data, indent=2) + "\n", encoding="utf-8")
        link = None
        try:
            validate_packet(generation / "packet.json", agent)
            validate_packet_index(generation / "packet-index.json", agent)
            if packet.read_bytes() == (generation / "packet.json").read_bytes():
                import shutil
                shutil.rmtree(generation)
                return
            link = directory / f".current.{uuid.uuid4()}.tmp"
            link.symlink_to(generation.relative_to(directory))
            os.replace(link, current)
            # ponytail: retain old immutable generations so in-flight readers remain valid;
            # add age-based pruning only if packet history causes measurable disk growth.
            directory_fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except Exception:
            import shutil
            if link is not None:
                link.unlink(missing_ok=True)
            shutil.rmtree(generation, ignore_errors=True)
            raise


def reconcile_agent(driver, agent, root=AGENTS_ROOT):
    group_id = GROUP_PREFIX + agent
    database = os.getenv("NEO4J_DATABASE", "neo4j")
    with driver.session(database=database) as session:
        rows = session.run(
            PACKET_QUERY, agent_slug=agent, group_id=group_id, content_digest_property="content_digest"
        ).data()
    packet = agent_workspace(root, agent) / "expertise" / "packet" / "packet.json"
    data = packet_from_rows(agent, rows)
    publish_packet_snapshot(packet.parent, agent, data)
    # Packet files are durable. Archive/remove only sources whose complete
    # validated episode content is now present in the graph.
    ingested = _confirmed_digests(rows)
    archive_outbox(agent, root, ingested)
    clear_irfs(agent, root, ingested)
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
