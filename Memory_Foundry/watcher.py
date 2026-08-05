#!/usr/bin/env python3
"""Forward changed IRFS records to Graphiti.

Requires Neo4j credentials in the environment. The watcher does not write to
IRFS; it only reads and forwards changes.
"""

import asyncio
import hashlib
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from graphiti_core import Graphiti
from graphiti_core.cross_encoder.openai_reranker_client import OpenAIRerankerClient
from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
from graphiti_core.llm_client.config import LLMConfig
from graphiti_core.llm_client.openai_client import OpenAIClient
from graphiti_core.driver.neo4j_driver import Neo4jDriver
from graphiti_core.nodes import EpisodeType
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

load_dotenv()
IRFS_FILE = Path(os.getenv("IRFS_DIR", "/workspace/irfs")) / "IRFS.json"
# Persist successful forwards so restarting the watcher cannot ingest the same
# complete IRFS document as a new Graphiti episode.
FORWARDED_DIGESTS_FILE = Path(
    os.getenv(
        "IRFS_FORWARDED_DIGESTS_FILE",
        str(Path(__file__).resolve().parent / ".irfs-forwarded-digests.json"),
    )
)


def read_irfs():
    with IRFS_FILE.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or not data.get("subagent_name"):
        raise ValueError("IRFS.json must contain a non-empty subagent_name")
    return data


async def send_to_graphiti(data):
    uri = os.environ["NEO4J_URI"]
    user = os.environ["NEO4J_USER"]
    password = os.environ["NEO4J_PASSWORD"]
    llm_config = LLMConfig(
        api_key=os.environ["OPENAI_API_KEY"],
        base_url=os.getenv("OPENAI_BASE_URL"),
        model=os.getenv("OPENAI_MODEL"),
        small_model=os.getenv("OPENAI_SMALL_MODEL"),
    )
    embedding_config = OpenAIEmbedderConfig(
        api_key=os.environ["EMBEDDING_API_KEY"],
        base_url=os.getenv("EMBEDDING_BASE_URL"),
        embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
        embedding_dim=int(os.getenv("EMBEDDING_DIM", "1536")),
    )
    graphiti = Graphiti(
        graph_driver=Neo4jDriver(
            uri,
            user,
            password,
            database=os.getenv("NEO4J_DATABASE", "neo4j"),
        ),
        llm_client=OpenAIClient(config=llm_config),
        embedder=OpenAIEmbedder(config=embedding_config),
        cross_encoder=OpenAIRerankerClient(config=llm_config),
    )
    try:
        await graphiti.build_indices_and_constraints()
        subagent = data["subagent_name"]
        now = datetime.now(timezone.utc)
        digest = hashlib.sha256(
            json.dumps(data, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        await graphiti.add_episode(
            name=f"IRFS update {subagent} {digest}",
            episode_body=json.dumps(data),
            source=EpisodeType.json,
            source_description=f"IRFS session record from subagent: {subagent}",
            reference_time=now,
        )
    finally:
        await graphiti.close()


class IRFSHandler(FileSystemEventHandler):
    def __init__(self):
        self._thread_lock = threading.Lock()
        self.forwarded_digests = self._load_forwarded_digests()

    @staticmethod
    def _load_forwarded_digests():
        try:
            value = json.loads(FORWARDED_DIGESTS_FILE.read_text(encoding="utf-8"))
            return set(value) if isinstance(value, list) else set()
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return set()

    def _save_forwarded_digest(self, digest):
        FORWARDED_DIGESTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FORWARDED_DIGESTS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(sorted(self.forwarded_digests), indent=2) + "\n", encoding="utf-8")
        tmp.replace(FORWARDED_DIGESTS_FILE)

    def _forward(self, path):
        if Path(path).resolve() != IRFS_FILE.resolve():
            return
        # Watchdog may emit modified/moved events close together. Serialize the
        # read/send/mark sequence so two callbacks cannot ingest one digest.
        with self._thread_lock:
            try:
                data = read_irfs()
                digest = hashlib.sha256(
                    json.dumps(data, sort_keys=True).encode("utf-8")
                ).hexdigest()
                if digest in self.forwarded_digests:
                    return
                asyncio.run(send_to_graphiti(data))
                self.forwarded_digests.add(digest)
                self._save_forwarded_digest(digest)
                print(f"Forwarded {IRFS_FILE} from {data['subagent_name']}", flush=True)
            except Exception as error:  # keep watching after malformed/intermediate writes
                print(f"IRFS forwarding failed: {error}", file=sys.stderr, flush=True)

    def on_created(self, event):
        if not event.is_directory:
            self._forward(event.src_path)

    def on_modified(self, event):
        if not event.is_directory:
            self._forward(event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            self._forward(event.dest_path)


def main():
    if not IRFS_FILE.exists():
        raise SystemExit(f"IRFS file not found: {IRFS_FILE}")
    handler = IRFSHandler()
    observer = Observer()
    observer.schedule(handler, str(IRFS_FILE.parent), recursive=False)
    observer.start()
    print(f"Watching {IRFS_FILE}; press Ctrl-C to stop", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()


if __name__ == "__main__":
    main()
