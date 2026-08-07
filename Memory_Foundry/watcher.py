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
EPISODE_KEYS = {
    "episode_id", "recorded_at", "category", "procedure", "result",
    "action_taken", "error_encountered", "lesson", "prevention",
}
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


def valid_procedure(value):
    """Validate a rich, agent-authored operational procedure object."""
    if not isinstance(value, dict) or set(value) != PROCEDURE_KEYS:
        return False
    for field, maximum in PROCEDURE_TEXT_LIMITS.items():
        try:
            text = _plain_string(value[field], f"procedure.{field}", maximum)
        except ValueError:
            return False
        if URL_PATTERN.search(text) or FORBIDDEN_MEMORY_TERMS.search(text):
            return False
    for field in PROCEDURE_LIST_FIELDS:
        values = value[field]
        if not isinstance(values, list) or not values or len(values) > 12:
            return False
        for index, item in enumerate(values):
            try:
                text = _plain_string(item, f"procedure.{field}[{index}]", 500)
            except ValueError:
                return False
            if URL_PATTERN.search(text) or FORBIDDEN_MEMORY_TERMS.search(text):
                return False
    return True


def procedure_policy():
    return "a rich operational procedure object with name, definition, applies_when, avoid_when, and steps"


def valid_uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value.lower()
    except (ValueError, AttributeError):
        return False


def discover_irfs(root=AGENTS_ROOT):
    """Return only canonical per-agent IRFS paths."""
    root = Path(root)
    return sorted(
        path for path in root.glob("*/expertise/irfs/IRFS.json")
        if path.is_file() and path.parent.parent.parent.parent == root
    )


def agent_from_path(path, root=AGENTS_ROOT):
    path, root = Path(path).resolve(), Path(root).resolve()
    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise ValueError("IRFS path is outside the subagent root") from error
    if len(relative.parts) != 4 or relative.parts[1:] != ("expertise", "irfs", "IRFS.json"):
        raise ValueError("IRFS path is not a canonical agent IRFS path")
    return relative.parts[0]


def _plain_string(value, field, maximum=1000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{field} must be a non-empty string of at most {maximum} characters")
    if any(ord(char) < 32 and char not in "\t\n" for char in value):
        raise ValueError(f"{field} contains control characters")
    return value.strip()


def validate_episode(episode):
    if not isinstance(episode, dict) or set(episode) != EPISODE_KEYS:
        raise ValueError("each episode must use the closed operational episode schema")
    episode_id = _plain_string(episode["episode_id"], "episode_id", 36)
    if not valid_uuid(episode_id):
        raise ValueError("episode_id must be a UUID")
    recorded_at = _plain_string(episode["recorded_at"], "recorded_at", 64)
    try:
        if datetime.fromisoformat(recorded_at.replace("Z", "+00:00")).tzinfo is None:
            raise ValueError
    except ValueError as error:
        raise ValueError("recorded_at must be an ISO-8601 timestamp with timezone") from error
    if episode["category"] not in CATEGORIES or episode["result"] not in RESULTS:
        raise ValueError("invalid operational category or result")
    if not valid_procedure(episode["procedure"]):
        raise ValueError("invalid or non-operational procedure: " + procedure_policy())
    for field in OPERATIONAL_TEXT_FIELDS:
        value = _plain_string(episode[field], field, 500)
        match = URL_PATTERN.search(value) or FORBIDDEN_MEMORY_TERMS.search(value)
        if match:
            raise ValueError(f"financial-memory firewall rejected {field} (matched {match.group(0)!r})")
    if episode["error_encountered"].strip().lower() == "none" and episode["result"] == "failed":
        raise ValueError("failed episodes must describe the operational error encountered")
    return episode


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
              e.category = $category,
              e.result = $result,
              e.action_taken = $action_taken,
              e.error_encountered = $error_encountered,
              e.lesson = $lesson,
              e.prevention = $prevention,
              e.recorded_at = datetime($recorded_at)
WITH a, e
WHERE e.agent_slug = $agent_slug AND e.group_id = $group_id
SET e.category = $category,
    e.result = $result,
    e.action_taken = $action_taken,
    e.error_encountered = $error_encountered,
    e.lesson = $lesson,
    e.prevention = $prevention,
    e.recorded_at = datetime($recorded_at)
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
        "category": episode["category"],
        "result": episode["result"],
        "action_taken": episode["action_taken"],
        "error_encountered": episode["error_encountered"],
        "lesson": episode["lesson"],
        "prevention": episode["prevention"],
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
        raise ValueError("episode_id is already owned by another agent")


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
    def _key(agent, episode_id, digest):
        return canonical_digest({"agent": agent, "episode_id": episode_id, "content_digest": digest})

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
        key, now = self._key(agent, episode["episode_id"], digest), utc_now()
        with self._connect() as connection:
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

    def process(self, path):
        """Filesystem-facing path: validate and enqueue only."""
        agent = agent_from_path(path, self.root)
        for episode in validate_irfs(path, self.root)["episodes"]:
            self.store.enqueue(path, agent, episode)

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
        print(f"Watching {self.root}/*/expertise/irfs/IRFS.json with {self.worker_limit} ingestion worker(s); press Ctrl-C to stop", flush=True)
        # Agents write the inbox through a mounted filesystem. A JSON document can
        # therefore be observed between truncate and completion. Require the same
        # size/mtime on two polls before reading it, and remember rejected stamps so
        # one bad snapshot cannot flood stderr forever. A later write gets a new
        # stamp and is still retried normally.
        mtimes, stable_stamps, active = {}, {}, []
        with ThreadPoolExecutor(max_workers=self.worker_limit) as pool:
            while True:
                for path in discover_irfs(self.root):
                    try:
                        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
                        if stable_stamps.get(path) != stamp:
                            stable_stamps[path] = stamp
                            continue
                        if mtimes.get(path) == stamp:
                            continue
                        try:
                            self.process(path)
                        except Exception as error:
                            print(f"IRFS rejected {path}: {error}", file=sys.stderr, flush=True)
                        finally:
                            # Rejections are terminal for this exact snapshot;
                            # agents must write a corrected snapshot to retry.
                            mtimes[path] = stamp
                    except Exception as error:
                        print(f"IRFS rejected {path}: {error}", file=sys.stderr, flush=True)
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
