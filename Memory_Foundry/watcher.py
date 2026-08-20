#!/usr/bin/env python3
"""Watch every research agent IRFS and ingest operational episodes only."""

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:  # Pure validation/tests need only the standard library.
    pass
AGENTS_ROOT = Path(os.getenv("SUBAGENTS_ROOT", ROOT / "example_subagents"))
STATE_FILE = Path(os.getenv("INGESTION_QUEUE_FILE", Path(__file__).resolve().parent / ".ingestion-queue.sqlite3"))
POLL_SECONDS = float(os.getenv("IRFS_POLL_SECONDS", "2"))
WORKER_LIMIT = max(1, int(os.getenv("IRFS_INGEST_WORKERS", "1")))
RETRY_SECONDS = max(0, float(os.getenv("IRFS_RETRY_SECONDS", "30")))
COMPLETED_RETENTION_DAYS = max(0, int(os.getenv("INGESTION_COMPLETED_RETENTION_DAYS", "90")))
GROUP_PREFIX = "operational-memory-"
CATEGORIES = {"workflow", "tooling", "source-selection", "verification", "error-recovery", "coordination"}
RESULTS = {"worked", "failed", "mixed", "unknown"}
TOP_LEVEL_KEYS = {"schema_version", "subagent_name", "episodes"}
EVENT_KEYS = {"schema_version", "subagent_name", "episode"}
EPISODE_KEYS = {
    "episode_id", "recorded_at", "category", "procedure", "result",
    "action_taken", "error_encountered", "lesson", "prevention",
}
PROVENANCE_KEYS = {"source", "writer", "run_id", "evaluation_id"}
V3_EPISODE_KEYS = EPISODE_KEYS | {"provenance"}
OPERATIONAL_TEXT_FIELDS = ("action_taken", "error_encountered", "lesson", "prevention")
FORBIDDEN_MEMORY_TERMS = re.compile(
    r"(?i)\b(?:ticker|company|stock|share|price|valuation|forecast|revenue|earnings|profit|"
    r"investment|recommendation|thesis|market[- ]cap|financial metric|target price)\b"
)
URL_PATTERN = re.compile(r"(?i)(?:https?://|www\.)")
PROCEDURE_KEYS = {"name", "definition", "applies_when", "avoid_when", "steps"}
PROCEDURE_TEXT_LIMITS = {
    "name": 200,
    "definition": 1000,
}
PROCEDURE_LIST_FIELDS = ("applies_when", "avoid_when", "steps")


class EpisodeValidationError(ValueError):
    def __init__(self, reason, field=None):
        super().__init__(reason)
        self.field = field


def validate_procedure(value):
    """Validate a rich, agent-authored operational procedure object."""
    if not isinstance(value, dict) or set(value) != PROCEDURE_KEYS:
        raise EpisodeValidationError("procedure must use the closed rich-procedure schema", "procedure")
    for field, maximum in PROCEDURE_TEXT_LIMITS.items():
        text = _plain_string(value[field], f"procedure.{field}", maximum)
        match = URL_PATTERN.search(text) or FORBIDDEN_MEMORY_TERMS.search(text)
        if match:
            raise EpisodeValidationError(
                f"financial-memory firewall rejected procedure.{field} (matched {match.group(0)!r})",
                f"procedure.{field}",
            )
    for field in PROCEDURE_LIST_FIELDS:
        values = value[field]
        if not isinstance(values, list) or not values or len(values) > 12:
            raise EpisodeValidationError(
                f"procedure.{field} must be a non-empty array of at most 12 strings", f"procedure.{field}"
            )
        for index, item in enumerate(values):
            path = f"procedure.{field}[{index}]"
            text = _plain_string(item, path, 500)
            match = URL_PATTERN.search(text) or FORBIDDEN_MEMORY_TERMS.search(text)
            if match:
                raise EpisodeValidationError(
                    f"financial-memory firewall rejected {path} (matched {match.group(0)!r})", path
                )
    return value


def valid_procedure(value):
    try:
        validate_procedure(value)
        return True
    except ValueError:
        return False


def valid_uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value.lower()
    except (ValueError, AttributeError):
        return False


def agent_workspace(root, agent):
    """Return the agent's required Workspace directory."""
    return Path(root) / agent / "Workspace"


def discover_irfs(root=AGENTS_ROOT):
    """Return only canonical per-agent legacy IRFS paths."""
    root = Path(root)
    return sorted(
        path for path in root.glob("*/Workspace/expertise/irfs/IRFS.json")
        if path.is_file()
    )


def discover_outbox(root=AGENTS_ROOT):
    """Return committed events only; .tmp and other unready names are ignored."""
    root = Path(root)
    return sorted(
        path for path in root.glob("*/Workspace/expertise/irfs/outbox/*.json")
        if path.is_file()
    )


def agent_from_path(path, root=AGENTS_ROOT):
    path, root = Path(path).resolve(), Path(root).resolve()
    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise ValueError("IRFS path is outside the subagent root") from error
    if len(relative.parts) != 5 or relative.parts[1:] != ("Workspace", "expertise", "irfs", "IRFS.json"):
        raise ValueError("IRFS path is not a canonical Workspace agent IRFS path")
    return relative.parts[0]


def agent_from_event_path(path, root=AGENTS_ROOT):
    path, root = Path(path).resolve(), Path(root).resolve()
    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise ValueError("event path is outside the subagent root") from error
    if len(relative.parts) != 6 or relative.parts[1:5] != ("Workspace", "expertise", "irfs", "outbox"):
        raise ValueError("event path is not a canonical Workspace agent outbox path")
    return relative.parts[0]


def _plain_string(value, field, maximum=1000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise EpisodeValidationError(
            f"{field} must be a non-empty string of at most {maximum} characters", field
        )
    if any(ord(char) < 32 and char not in "\t\n" for char in value):
        raise EpisodeValidationError(f"{field} contains control characters", field)
    return value.strip()


def validate_provenance(value):
    """Validate source attribution carried by v3 operational episodes."""
    if not isinstance(value, dict) or set(value) != PROVENANCE_KEYS:
        raise EpisodeValidationError("provenance must use the closed provenance schema", "provenance")
    source = value.get("source")
    if source not in {"subagent", "mirror"}:
        raise EpisodeValidationError("provenance.source must be subagent or mirror", "provenance.source")
    writer = _plain_string(value.get("writer"), "provenance.writer", 200)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", writer):
        raise EpisodeValidationError("provenance.writer must be a lowercase agent slug", "provenance.writer")
    if not valid_uuid(value.get("run_id")):
        raise EpisodeValidationError("provenance.run_id must be a UUID", "provenance.run_id")
    evaluation_id = value.get("evaluation_id")
    if source == "mirror":
        if not valid_uuid(evaluation_id):
            raise EpisodeValidationError("mirror provenance.evaluation_id must be a UUID", "provenance.evaluation_id")
    elif evaluation_id is not None:
        raise EpisodeValidationError("subagent provenance.evaluation_id must be null", "provenance.evaluation_id")
    return value


def validate_episode(episode, schema_version=None):
    if not isinstance(episode, dict) or (set(episode) != EPISODE_KEYS and set(episode) != V3_EPISODE_KEYS):
        raise EpisodeValidationError("each episode must use a closed operational episode schema", "episode")
    is_v3 = set(episode) == V3_EPISODE_KEYS
    if schema_version == 2 and is_v3:
        raise EpisodeValidationError("schema version 2 events cannot include provenance", "episode.provenance")
    if schema_version == 3 and not is_v3:
        raise EpisodeValidationError("schema version 3 events require provenance", "episode.provenance")
    if is_v3:
        validate_provenance(episode["provenance"])
    episode_id = _plain_string(episode["episode_id"], "episode_id", 36)
    if not valid_uuid(episode_id):
        raise EpisodeValidationError("episode_id must be a UUID", "episode_id")
    recorded_at = _plain_string(episode["recorded_at"], "recorded_at", 64)
    try:
        if datetime.fromisoformat(recorded_at.replace("Z", "+00:00")).tzinfo is None:
            raise ValueError
    except ValueError as error:
        raise EpisodeValidationError(
            "recorded_at must be an ISO-8601 timestamp with timezone", "recorded_at"
        ) from error
    if episode["category"] not in CATEGORIES:
        raise EpisodeValidationError("invalid operational category", "category")
    if episode["result"] not in RESULTS:
        raise EpisodeValidationError("invalid operational result", "result")
    validate_procedure(episode["procedure"])
    for field in OPERATIONAL_TEXT_FIELDS:
        value = _plain_string(episode[field], field, 500)
        match = URL_PATTERN.search(value) or FORBIDDEN_MEMORY_TERMS.search(value)
        if match:
            raise EpisodeValidationError(
                f"financial-memory firewall rejected {field} (matched {match.group(0)!r})", field
            )
    if episode["error_encountered"].strip().lower() == "none" and episode["result"] == "failed":
        raise EpisodeValidationError(
            "failed episodes must describe the operational error encountered", "error_encountered"
        )
    return episode


def validate_event(path, root=AGENTS_ROOT):
    """Validate one committed, identity-bound outbox event."""
    agent = agent_from_event_path(path, root)
    with Path(path).open(encoding="utf-8") as file:
        data = json.load(file)
    schema_version = data.get("schema_version") if isinstance(data, dict) else None
    if not isinstance(data, dict) or set(data) != EVENT_KEYS or schema_version not in {2, 3}:
        raise EpisodeValidationError("event must use operational outbox schema version 2 or 3", "$")
    if data.get("subagent_name") != agent:
        raise EpisodeValidationError(f"subagent_name must match containing directory: {agent}", "subagent_name")
    episode = validate_episode(data.get("episode"), schema_version=schema_version)
    if Path(path).name != episode["episode_id"] + ".json":
        raise EpisodeValidationError("committed filename must be <episode_id>.json", "episode_id")
    return data


def validate_irfs(path, root=AGENTS_ROOT):
    """Validate identity, closed operational schema, and the financial firewall."""
    agent = agent_from_path(path, root)
    with Path(path).open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or set(data) != TOP_LEVEL_KEYS or data.get("schema_version") != 2:
        raise ValueError("IRFS must use operational schema version 2 with no extra fields")
    if data.get("subagent_name") != agent:
        raise ValueError(f"subagent_name must match containing directory: {agent}")
    if not isinstance(data.get("episodes"), list):
        raise ValueError("episodes must be an array")
    ids = []
    for index, episode in enumerate(data["episodes"]):
        try:
            ids.append(validate_episode(episode)["episode_id"])
        except ValueError as error:
            episode_id = episode.get("episode_id") if isinstance(episode, dict) else None
            suffix = f" (episode {index}, {episode_id})" if episode_id else f" (episode {index})"
            raise ValueError(f"{error}{suffix}") from error
    if len(ids) != len(set(ids)):
        raise ValueError("episode_id values must be unique within an IRFS")
    return data


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def group_id(agent):
    return GROUP_PREFIX + agent


def procedure_key(procedure):
    return canonical_digest(procedure)


SCHEMA_QUERIES = (
    "CREATE CONSTRAINT agent_slug IF NOT EXISTS FOR (a:Agent) REQUIRE a.slug IS UNIQUE",
    "CREATE CONSTRAINT operational_episode_id IF NOT EXISTS FOR (e:OperationalEpisode) REQUIRE e.episode_id IS UNIQUE",
    "CREATE CONSTRAINT procedure_key IF NOT EXISTS FOR (p:Procedure) REQUIRE p.procedure_key IS UNIQUE",
    "CREATE INDEX operational_episode_group_recorded IF NOT EXISTS FOR (e:OperationalEpisode) ON (e.group_id, e.recorded_at)",
    "CREATE INDEX operational_episode_agent_recorded IF NOT EXISTS FOR (e:OperationalEpisode) ON (e.agent_slug, e.recorded_at)",
)

WRITE_EPISODE_QUERY = """
MERGE (a:Agent {slug: $agent_slug})
SET a.display_name = $display_name,
    a.group_id = $group_id
MERGE (e:OperationalEpisode {episode_id: $episode_id})
ON CREATE SET e.agent_slug = $agent_slug,
              e.group_id = $group_id,
              e.content_digest = $content_digest,
              e.category = $category,
              e.result = $result,
              e.action_taken = $action_taken,
              e.error_encountered = $error_encountered,
              e.lesson = $lesson,
              e.prevention = $prevention,
              e.provenance_source = $provenance_source,
              e.provenance_writer = $provenance_writer,
              e.provenance_run_id = $provenance_run_id,
              e.provenance_evaluation_id = $provenance_evaluation_id,
              e.recorded_at = datetime($recorded_at)
WITH a, e
WHERE e.agent_slug = $agent_slug AND e.group_id = $group_id
  AND (e.content_digest = $content_digest OR (
    e.content_digest IS NULL
    AND e.category = $category AND e.result = $result
    AND e.action_taken = $action_taken AND e.error_encountered = $error_encountered
    AND e.lesson = $lesson AND e.prevention = $prevention
    AND e.recorded_at = datetime($recorded_at)
    AND EXISTS {
      MATCH (e)-[:OBSERVED_PROCEDURE]->(:Procedure {procedure_key: $procedure_key})
    }
  ))
SET e.content_digest = coalesce(e.content_digest, $content_digest)
MERGE (p:Procedure {procedure_key: $procedure_key})
SET p.name = $procedure_name,
    p.definition = $procedure_definition,
    p.applies_when = $procedure_applies_when,
    p.avoid_when = $procedure_avoid_when,
    p.steps = $procedure_steps,
    p.allowed = true
MERGE (a)-[:RECORDED]->(e)
MERGE (e)-[:OBSERVED_PROCEDURE]->(p)
RETURN e.episode_id AS episode_id
"""


def ensure_schema(driver):
    database = os.getenv("NEO4J_DATABASE", "neo4j")
    with driver.session(database=database) as session:
        for query in SCHEMA_QUERIES:
            session.run(query).consume()


def write_episode(driver, agent, episode):
    """MERGE one validated episode into its owning agent's deterministic graph."""
    validate_episode(episode)
    parameters = {
        "agent_slug": agent,
        "display_name": agent,
        "group_id": group_id(agent),
        "episode_id": episode["episode_id"],
        "content_digest": canonical_digest(episode),
        "category": episode["category"],
        "result": episode["result"],
        "action_taken": episode["action_taken"],
        "error_encountered": episode["error_encountered"],
        "lesson": episode["lesson"],
        "prevention": episode["prevention"],
        "provenance_source": episode.get("provenance", {}).get("source"),
        "provenance_writer": episode.get("provenance", {}).get("writer"),
        "provenance_run_id": episode.get("provenance", {}).get("run_id"),
        "provenance_evaluation_id": episode.get("provenance", {}).get("evaluation_id"),
        "recorded_at": episode["recorded_at"],
        "procedure_key": procedure_key(episode["procedure"]),
        "procedure_name": episode["procedure"]["name"],
        "procedure_definition": episode["procedure"]["definition"],
        "procedure_applies_when": episode["procedure"]["applies_when"],
        "procedure_avoid_when": episode["procedure"]["avoid_when"],
        "procedure_steps": episode["procedure"]["steps"],
    }
    database = os.getenv("NEO4J_DATABASE", "neo4j")
    with driver.session(database=database) as session:
        record = session.run(WRITE_EPISODE_QUERY, **parameters).single()
    if record is None:
        raise ValueError("episode_id is already owned by another agent or has different content")


def send_to_neo4j(agent, episode):
    """Write one already-firewalled operational episode without inference."""
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
    )
    try:
        ensure_schema(driver)
        write_episode(driver, agent, episode)
    finally:
        driver.close()


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class IngestionQueue:
    """SQLite transport queue containing only validated operational episodes."""

    def __init__(self, path=STATE_FILE, recover_in_flight=True, retention_days=COMPLETED_RETENTION_DAYS):
        self.path = Path(path)
        self.retention_days = retention_days
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS ingestion_jobs (
                    job_key TEXT PRIMARY KEY,
                    agent TEXT NOT NULL,
                    source_irfs_path TEXT NOT NULL,
                    episode_id TEXT NOT NULL,
                    content_digest TEXT NOT NULL,
                    episode_payload TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','in_flight','completed','failed')),
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    last_error TEXT
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS ingestion_jobs_status ON ingestion_jobs(status, created_at)")
            connection.execute("CREATE INDEX IF NOT EXISTS ingestion_jobs_agent ON ingestion_jobs(agent, created_at)")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS ingested_events (
                    agent TEXT NOT NULL,
                    episode_id TEXT NOT NULL,
                    content_digest TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    PRIMARY KEY (agent, episode_id)
                )
            """)
            connection.execute("""
                INSERT OR IGNORE INTO ingested_events (agent, episode_id, content_digest, completed_at)
                SELECT agent, episode_id, content_digest, completed_at FROM ingestion_jobs
                WHERE status='completed' AND completed_at IS NOT NULL ORDER BY completed_at
            """)
            if recover_in_flight:
                now = utc_now()
                connection.execute(
                    "UPDATE ingestion_jobs SET status='failed', updated_at=?, last_error=? WHERE status='in_flight'",
                    (now, "watcher stopped while job was in flight"),
                )
        self.prune_completed()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.execute("PRAGMA synchronous=FULL")
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _key(agent, episode_id, _digest=None):
        return canonical_digest({"agent": agent, "episode_id": episode_id})

    @staticmethod
    def _job(row):
        job = dict(row)
        job["episode"] = json.loads(job.pop("episode_payload"))
        job["job_id"] = job["job_key"]
        return job

    def enqueue(self, source_path, agent, episode):
        validate_episode(episode)  # Firewall runs before SQLite receives payload text.
        payload = json.dumps(episode, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(payload.encode()).hexdigest()
        key, now = self._key(agent, episode["episode_id"]), utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """SELECT content_digest FROM ingestion_jobs WHERE agent=? AND episode_id=?
                   UNION ALL
                   SELECT content_digest FROM ingested_events WHERE agent=? AND episode_id=? LIMIT 1""",
                (agent, episode["episode_id"], agent, episode["episode_id"]),
            ).fetchone()
            if existing:
                if existing["content_digest"] != digest:
                    raise EpisodeValidationError(
                        "episode_id is already queued with different content", "episode_id"
                    )
                return False
            cursor = connection.execute(
                """INSERT OR IGNORE INTO ingestion_jobs
                   (job_key, agent, source_irfs_path, episode_id, content_digest, episode_payload,
                    status, attempt_count, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?)""",
                (key, agent, str(Path(source_path).resolve()), episode["episode_id"], digest, payload, now, now),
            )
            return cursor.rowcount == 1

    def list(self):
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM ingestion_jobs ORDER BY created_at, job_key").fetchall()
        return [self._job(row) for row in rows]

    def ready(self, retry_seconds=RETRY_SECONDS):
        now, ready, blocked_agents = datetime.now(timezone.utc), [], set()
        for job in self.list():
            if job["status"] not in {"pending", "in_flight", "failed"}:
                continue
            if job["agent"] in blocked_agents:
                continue
            blocked_agents.add(job["agent"])
            if job["status"] == "pending":
                ready.append(job)
            elif job["status"] == "failed" and (now - datetime.fromisoformat(job["updated_at"])).total_seconds() >= retry_seconds:
                ready.append(job)
        return ready

    def claim(self, key):
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM ingestion_jobs WHERE job_key=?", (key,)).fetchone()
            if not row or row["status"] not in {"pending", "failed"}:
                return None
            earlier = connection.execute(
                """SELECT 1 FROM ingestion_jobs
                   WHERE agent=? AND status IN ('pending','in_flight','failed')
                     AND (created_at < ? OR (created_at = ? AND job_key < ?)) LIMIT 1""",
                (row["agent"], row["created_at"], row["created_at"], key),
            ).fetchone()
            active = connection.execute(
                "SELECT 1 FROM ingestion_jobs WHERE agent=? AND status='in_flight' LIMIT 1", (row["agent"],)
            ).fetchone()
            if earlier or active:
                return None
            now = utc_now()
            connection.execute(
                """UPDATE ingestion_jobs SET status='in_flight', attempt_count=attempt_count+1,
                   started_at=?, updated_at=?, last_error=NULL WHERE job_key=?""",
                (now, now, key),
            )
            row = connection.execute("SELECT * FROM ingestion_jobs WHERE job_key=?", (key,)).fetchone()
            return self._job(row)

    def fail(self, key, error):
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                "UPDATE ingestion_jobs SET status='failed', updated_at=?, last_error=? WHERE job_key=?",
                (now, str(error)[:500], key),
            )

    def complete(self, key):
        now = utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT OR IGNORE INTO ingested_events (agent, episode_id, content_digest, completed_at)
                   SELECT agent, episode_id, content_digest, ? FROM ingestion_jobs WHERE job_key=?""",
                (now, key),
            )
            connection.execute(
                """UPDATE ingestion_jobs SET status='completed', updated_at=?, completed_at=?,
                   last_error=NULL WHERE job_key=?""",
                (now, now, key),
            )
        self.prune_completed()

    def prune_completed(self, retention_days=None):
        days = self.retention_days if retention_days is None else retention_days
        if days <= 0:
            return 0
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM ingestion_jobs WHERE status='completed' AND completed_at IS NOT NULL AND completed_at < ?",
                (cutoff,),
            )
            return cursor.rowcount


class Watcher:
    def __init__(self, root=AGENTS_ROOT, state_file=STATE_FILE, sender=send_to_neo4j, worker_limit=WORKER_LIMIT):
        self.root, self.store, self.sender = Path(root), IngestionQueue(state_file), sender
        self.worker_limit = max(1, worker_limit)

    def reject(self, agent, path, error, episode_id=None, source_key=None):
        """Keep the source and atomically publish a machine-readable rejection report."""
        path = Path(path)
        rejected = agent_workspace(self.root, agent) / "expertise" / "irfs" / "rejected"
        rejected.mkdir(parents=True, exist_ok=True)
        key = source_key or path.name
        safe_key = re.sub(r"[^a-zA-Z0-9._-]", "_", key)
        report = rejected / f"{safe_key}.rejection.json"
        data = {
            "schema_version": 1,
            "status": "rejected",
            "subagent_name": agent,
            "episode_id": episode_id,
            "source": key,
            "field": getattr(error, "field", None),
            "reason": str(error),
            "rejected_at": utc_now(),
        }
        temporary = report.with_suffix(report.suffix + ".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(report)
        return report

    def process_legacy(self, path):
        """Enqueue valid legacy entries independently; preserve and report invalid ones."""
        agent = agent_from_path(path, self.root)
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            self.reject(agent, path, EpisodeValidationError(str(error), "$"))
            return
        if not isinstance(data, dict) or set(data) != TOP_LEVEL_KEYS or data.get("schema_version") != 2:
            self.reject(agent, path, EpisodeValidationError(
                "IRFS must use operational schema version 2 with no extra fields", "$"
            ))
            return
        if data.get("subagent_name") != agent:
            self.reject(agent, path, EpisodeValidationError(
                f"subagent_name must match containing directory: {agent}", "subagent_name"
            ))
            return
        if not isinstance(data.get("episodes"), list):
            self.reject(agent, path, EpisodeValidationError("episodes must be an array", "episodes"))
            return
        seen_ids = set()
        for index, episode in enumerate(data["episodes"]):
            episode_id = episode.get("episode_id") if isinstance(episode, dict) else None
            key = f"IRFS.json#episodes[{index}]"
            try:
                validate_episode(episode)
                if episode_id in seen_ids:
                    raise EpisodeValidationError("episode_id values must be unique within an IRFS", "episode_id")
                seen_ids.add(episode_id)
                self.store.enqueue(path, agent, episode)
            except (ValueError, TypeError) as error:
                self.reject(agent, path, error, episode_id, key)

    def process(self, path):
        """Validate and enqueue one committed event or each legacy entry independently."""
        path = Path(path)
        if path.name == "IRFS.json":
            self.process_legacy(path)
            return
        agent = agent_from_event_path(path, self.root)
        try:
            event = validate_event(path, self.root)
            self.store.enqueue(path, agent, event["episode"])
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as error:
            episode_id = path.stem if valid_uuid(path.stem) else None
            if episode_id is None:
                try:
                    candidate = json.loads(path.read_text(encoding="utf-8")).get("episode", {}).get("episode_id")
                    episode_id = candidate if isinstance(candidate, str) else None
                except (OSError, json.JSONDecodeError, AttributeError):
                    pass
            self.reject(agent, path, error, episode_id)

    def deliver(self, job):
        try:
            validate_episode(job["episode"])
            self.sender(job["agent"], job["episode"])
        except Exception as error:
            self.store.fail(job["job_id"], error)
            raise
        self.store.complete(job["job_id"])
        print(f"Recorded operational episode {job['agent']}/{job['episode_id']}", flush=True)

    @staticmethod
    def _log_failure(future):
        error = future.exception()
        if error:
            print(f"Operational-memory delivery failed; queued for retry: {error}", file=sys.stderr, flush=True)

    def start_ready(self, pool, active):
        active[:] = [future for future in active if not future.done()]
        for queued in self.store.ready()[:self.worker_limit - len(active)]:
            job = self.store.claim(queued["job_id"])
            if job:
                future = pool.submit(self.deliver, job)
                future.add_done_callback(self._log_failure)
                active.append(future)

    def run(self):
        print(
            f"Watching {self.root}/*/Workspace/expertise/irfs/outbox/*.json (plus legacy IRFS.json) "
            f"with {self.worker_limit} ingestion worker(s); press Ctrl-C to stop",
            flush=True,
        )
        mtimes, legacy_stamps, active = {}, {}, []
        with ThreadPoolExecutor(max_workers=self.worker_limit) as pool:
            while True:
                for path in discover_outbox(self.root) + discover_irfs(self.root):
                    try:
                        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
                        if path.name == "IRFS.json" and legacy_stamps.get(path) != stamp:
                            legacy_stamps[path] = stamp
                            continue  # Legacy direct writes still need two stable polls.
                        if mtimes.get(path) == stamp:
                            continue
                        try:
                            self.process(path)
                        except Exception as error:
                            print(f"IRFS source rejected {path}: {error}", file=sys.stderr, flush=True)
                        finally:
                            mtimes[path] = stamp
                    except Exception as error:
                        print(f"IRFS source rejected {path}: {error}", file=sys.stderr, flush=True)
                self.start_ready(pool, active)
                time.sleep(POLL_SECONDS)


def format_status(queue):
    jobs = queue.list()
    counts = {status: 0 for status in ("pending", "in_flight", "completed", "failed")}
    for job in jobs:
        counts[job["status"]] += 1
    lines = [" ".join(f"{status}={counts[status]}" for status in counts)]
    for job in jobs:
        line = f"{job['status']:10} attempts={job['attempt_count']} agent={job['agent']} episode={job['episode_id']} file={job['source_irfs_path']}"
        if job["last_error"]:
            line += f" error={job['last_error']}"
        lines.append(line)
    return "\n".join(lines)


def main():
    if "--status" in sys.argv:
        print(format_status(IngestionQueue(STATE_FILE, recover_in_flight=False)))
        return
    if not AGENTS_ROOT.is_dir():
        raise SystemExit(f"Subagent root not found: {AGENTS_ROOT}")
    try:
        Watcher().run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
