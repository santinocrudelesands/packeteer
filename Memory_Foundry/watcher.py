#!/usr/bin/env python3
"""Watch every research agent IRFS and ingest operational episodes only."""

import asyncio
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:  # Pure validation/tests need only the standard library.
    pass
AGENTS_ROOT = Path(os.getenv("SUBAGENTS_ROOT", ROOT / "example_subagents"))
STATE_FILE = Path(
    os.getenv(
        "IRFS_FORWARDED_DIGESTS_FILE",
        Path(__file__).resolve().parent / ".irfs-forwarded-digests.json",
    )
)
POLL_SECONDS = float(os.getenv("IRFS_POLL_SECONDS", "2"))
GROUP_PREFIX = "operational-memory:"
CATEGORIES = {"workflow", "tooling", "source-selection", "verification", "error-recovery", "coordination"}
RESULTS = {"worked", "failed", "mixed", "unknown"}
TOP_LEVEL_KEYS = {"schema_version", "subagent_name", "episodes"}
EPISODE_KEYS = {"episode_id", "recorded_at", "category", "procedure", "result"}
# A closed vocabulary is the firewall. Arbitrary prose cannot be classified safely
# with keywords, so it is never persisted.
ALLOWED_PROCEDURES = {
    "Cross-check sources before drafting",
    "Prefer primary sources",
    "Record source dates",
    "Separate observations from assumptions",
    "Validate output format before saving",
    "Use a fallback source when the primary source is unavailable",
    "Stop when required evidence is unavailable",
    "Deduplicate source results",
}
RETRY_PROCEDURE = re.compile(r"Retry after ([1-9]\d{0,2}|[1-2]\d{3}|3[0-5]\d{2}|3600) seconds")


def valid_procedure(value):
    return value in ALLOWED_PROCEDURES or RETRY_PROCEDURE.fullmatch(value) is not None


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
    if not valid_procedure(_plain_string(episode["procedure"], "procedure")):
        raise ValueError("financial-memory firewall rejected non-allowlisted procedure")
    return episode


def validate_irfs(path, root=AGENTS_ROOT):
    """Validate identity, closed operational schema, and the financial firewall."""
    agent = agent_from_path(path, root)
    with Path(path).open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or set(data) != TOP_LEVEL_KEYS or data.get("schema_version") != 1:
        raise ValueError("IRFS must use operational schema version 1 with no extra fields")
    if data.get("subagent_name") != agent:
        raise ValueError(f"subagent_name must match containing directory: {agent}")
    if not isinstance(data.get("episodes"), list):
        raise ValueError("episodes must be an array")
    ids = [validate_episode(episode)["episode_id"] for episode in data["episodes"]]
    if len(ids) != len(set(ids)):
        raise ValueError("episode_id values must be unique within an IRFS")
    return data


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def group_id(agent):
    return GROUP_PREFIX + agent


class DedupStore:
    """Atomic JSON checkpoint containing completed keys and the retry queue."""

    def __init__(self, path=STATE_FILE):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._active = set()
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            value = {}
        # Migrate the former completed-digest list without losing deduplication.
        self._completed = set(value if isinstance(value, list) else value.get("completed", []))
        self._pending = [] if isinstance(value, list) else value.get("pending", [])

    @staticmethod
    def _key(agent, episode_id, digest):
        return canonical_digest({"agent": agent, "episode_id": episode_id, "content_digest": digest})

    def _save(self):
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps({"completed": sorted(self._completed), "pending": self._pending}, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def enqueue(self, agent, episode):
        digest = canonical_digest(episode)
        key = self._key(agent, episode["episode_id"], digest)
        with self._lock:
            if key in self._completed or any(job["key"] == key for job in self._pending):
                return False
            self._pending.append({"key": key, "agent": agent, "episode": episode})
            self._save()
            return True

    def pending(self):
        with self._lock:
            return [job.copy() for job in self._pending]

    def claim(self, key):
        with self._lock:
            if key in self._active:
                return False
            self._active.add(key)
            return True

    def release(self, key):
        with self._lock:
            self._active.discard(key)

    def complete(self, key):
        with self._lock:
            self._active.discard(key)
            self._pending = [job for job in self._pending if job["key"] != key]
            self._completed.add(key)
            self._save()


async def send_to_graphiti(agent, episode):
    """Send one already-firewalled operational episode in its agent namespace."""
    from graphiti_core import Graphiti
    from graphiti_core.cross_encoder.openai_reranker_client import OpenAIRerankerClient
    from graphiti_core.driver.neo4j_driver import Neo4jDriver
    from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
    from graphiti_core.llm_client.config import LLMConfig
    from graphiti_core.llm_client.openai_client import OpenAIClient
    from graphiti_core.nodes import EpisodeType

    llm_config = LLMConfig(
        api_key=os.environ["OPENAI_API_KEY"], base_url=os.getenv("OPENAI_BASE_URL"),
        model=os.getenv("OPENAI_MODEL"), small_model=os.getenv("OPENAI_SMALL_MODEL"),
    )
    embedding_config = OpenAIEmbedderConfig(
        api_key=os.environ["EMBEDDING_API_KEY"], base_url=os.getenv("EMBEDDING_BASE_URL"),
        embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
        embedding_dim=int(os.getenv("EMBEDDING_DIM", "1536")),
    )
    graphiti = Graphiti(
        graph_driver=Neo4jDriver(os.environ["NEO4J_URI"], os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"], database=os.getenv("NEO4J_DATABASE", "neo4j")),
        llm_client=OpenAIClient(config=llm_config), embedder=OpenAIEmbedder(config=embedding_config),
        cross_encoder=OpenAIRerankerClient(config=llm_config),
    )
    try:
        await graphiti.build_indices_and_constraints()
        body = {key: episode[key] for key in ("category", "procedure", "result")}
        stable_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{group_id(agent)}:{episode['episode_id']}:{canonical_digest(episode)}"))
        await graphiti.add_episode(
            name=f"Operational lesson {agent} {episode['episode_id']}", episode_body=json.dumps(body),
            source=EpisodeType.json, source_description=f"Operational process memory for {agent}",
            reference_time=datetime.now(timezone.utc), group_id=group_id(agent), uuid=stable_uuid,
            custom_extraction_instructions="Extract only reusable operational process, tooling, verification, and error-recovery lessons.",
        )
    finally:
        await graphiti.close()


class Watcher:
    def __init__(self, root=AGENTS_ROOT, state_file=STATE_FILE, sender=send_to_graphiti):
        self.root, self.store, self.sender = Path(root), DedupStore(state_file), sender
        self._locks = {}
        self._locks_guard = threading.Lock()

    def _lock(self, agent):
        with self._locks_guard:
            return self._locks.setdefault(agent, threading.Lock())

    def process(self, path):
        agent = agent_from_path(path, self.root)
        for episode in validate_irfs(path, self.root)["episodes"]:
            self.store.enqueue(agent, episode)

    def deliver(self, job):
        with self._lock(job["agent"]):
            try:
                validate_episode(job["episode"])
                asyncio.run(self.sender(job["agent"], job["episode"]))
            except Exception:
                self.store.release(job["key"])
                raise
            self.store.complete(job["key"])
            print(f"Forwarded operational episode {job['agent']}/{job['episode']['episode_id']}", flush=True)

    @staticmethod
    def _log_failure(future, label):
        error = future.exception()
        if error:
            print(f"Operational-memory job failed; will retry ({label}): {error}", file=sys.stderr, flush=True)

    def run(self):
        print(f"Watching {self.root}/*/expertise/irfs/IRFS.json; press Ctrl-C to stop", flush=True)
        mtimes = {}
        with ThreadPoolExecutor(max_workers=10) as pool:
            while True:
                for path in discover_irfs(self.root):
                    try:
                        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
                        if mtimes.get(path) != stamp:
                            self.process(path)
                            mtimes[path] = stamp
                    except Exception as error:
                        print(f"IRFS rejected {path}: {error}", file=sys.stderr, flush=True)
                for job in self.store.pending():
                    if self.store.claim(job["key"]):
                        future = pool.submit(self.deliver, job)
                        future.add_done_callback(lambda done, key=job["key"]: self._log_failure(done, key))
                time.sleep(POLL_SECONDS)


def main():
    if not AGENTS_ROOT.is_dir():
        raise SystemExit(f"Subagent root not found: {AGENTS_ROOT}")
    try:
        Watcher().run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
