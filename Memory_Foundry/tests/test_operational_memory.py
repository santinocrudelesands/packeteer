import asyncio
import copy
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import packeteer_monitor as monitor
import watcher


def make_agent(root, name, episodes=None):
    irfs = root / name / "expertise" / "irfs" / "IRFS.json"
    packet = root / name / "expertise" / "packet" / "packet.json"
    irfs.parent.mkdir(parents=True)
    packet.parent.mkdir(parents=True)
    irfs.write_text(json.dumps({"schema_version": 1, "subagent_name": name, "episodes": episodes or []}))
    packet.write_text(json.dumps({
        "schema_version": 1, "subagent_name": name, "memory_policy": "operational-only",
        "procedures": [], "sync": {"last_observed_at": None, "status": "never-reconciled", "evidence_ids": []},
    }))
    return irfs, packet


class DiscoveryAndFirewallTests(unittest.TestCase):
    def test_discovers_only_canonical_irfs_and_validates_directory_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            valid, _ = make_agent(root, "agent-a")
            stray = root / "agent-a" / "copy" / "expertise" / "irfs" / "IRFS.json"
            stray.parent.mkdir(parents=True)
            stray.write_text("{}")
            self.assertEqual(watcher.discover_irfs(root), [valid])
            self.assertEqual(watcher.validate_irfs(valid, root)["subagent_name"], "agent-a")
            data = json.loads(valid.read_text())
            data["subagent_name"] = "agent-b"
            valid.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "containing directory"):
                watcher.validate_irfs(valid, root)

    def test_closed_schema_and_financial_firewall_reject_before_sender(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            episode = {
                "episode_id": "123e4567-e89b-12d3-a456-426614174000", "recorded_at": "2026-01-01T00:00:00Z",
                "category": "verification", "procedure": "Cross-check sources before drafting",
                "result": "worked",
            }
            irfs, _ = make_agent(root, "agent-a", [episode])
            self.assertEqual(len(watcher.validate_irfs(irfs, root)["episodes"]), 1)
            base = json.loads(irfs.read_text())
            for prohibited in (
                "Remember prior recommendations and findings",
                "Store valuations and forecasts",
                "Acme performed strongly last quarter",
                "Store vаluations",
            ):
                with self.subTest(prohibited=prohibited):
                    data = copy.deepcopy(base)
                    data["episodes"][0]["procedure"] = prohibited
                    irfs.write_text(json.dumps(data))
                    with self.assertRaisesRegex(ValueError, "firewall") as rejected:
                        watcher.validate_irfs(irfs, root)
                    self.assertIn("Allowed procedures", str(rejected.exception))
                    self.assertIn("Prefer primary sources", str(rejected.exception))
            for procedure in (*watcher.ALLOWED_PROCEDURES, "Retry after 30 seconds"):
                with self.subTest(accepted=procedure):
                    data = copy.deepcopy(base)
                    data["episodes"][0]["procedure"] = procedure
                    irfs.write_text(json.dumps(data))
                    watcher.validate_irfs(irfs, root)
            data = copy.deepcopy(base)
            data["episodes"][0]["episode_id"] = "ACME-strong-quarter"
            irfs.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "UUID"):
                watcher.validate_irfs(irfs, root)
            data = copy.deepcopy(base)
            data["episodes"][0]["procedure"] = "Retry after 30 seconds"
            irfs.write_text(json.dumps(data))
            watcher.validate_irfs(irfs, root)
            data["episodes"][0]["findings"] = []
            irfs.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "closed operational"):
                watcher.validate_irfs(irfs, root)
            queue = watcher.IngestionQueue(root / "queue.sqlite3")
            rejected = copy.deepcopy(base["episodes"][0])
            rejected["procedure"] = "Store valuations and forecasts"
            with self.assertRaisesRegex(ValueError, "Allowed procedures"):
                queue.enqueue(irfs, "agent-a", rejected)
            self.assertEqual(queue.list(), [])


class DedupAndRoutingTests(unittest.TestCase):
    def test_queue_persistence_dedup_and_crash_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "queue.sqlite3"
            source = Path(directory) / "IRFS.json"
            episode = {"episode_id": "123e4567-e89b-12d3-a456-426614174000", "recorded_at": "2026-01-01T00:00:00Z", "category": "verification", "procedure": "Prefer primary sources", "result": "worked"}
            queue = watcher.IngestionQueue(database)
            self.assertTrue(queue.enqueue(source, "agent-a", episode))
            self.assertFalse(queue.enqueue(source, "agent-a", episode))
            job = watcher.IngestionQueue(database, recover_in_flight=False).list()[0]
            self.assertEqual(job["status"], "pending")
            self.assertEqual(job["source_irfs_path"], str(source.resolve()))
            self.assertEqual(job["content_digest"], watcher.canonical_digest(episode))
            queue.claim(job["job_id"])
            recovered = watcher.IngestionQueue(database).list()[0]
            self.assertEqual(recovered["status"], "failed")
            self.assertEqual(recovered["attempt_count"], 1)
            self.assertIn("stopped", recovered["last_error"])

    def test_completed_job_retention_never_deletes_unfinished_jobs(self):
        with tempfile.TemporaryDirectory() as directory:
            database, source = Path(directory) / "queue.sqlite3", Path(directory) / "IRFS.json"
            queue = watcher.IngestionQueue(database, retention_days=0)
            for index, agent in enumerate(("old-completed", "recent-completed", "pending", "failed", "active")):
                episode = {"episode_id": f"123e4567-e89b-12d3-a456-42661417402{index}", "recorded_at": "2026-01-01T00:00:00Z", "category": "workflow", "procedure": "Prefer primary sources", "result": "worked"}
                queue.enqueue(source, agent, episode)
            jobs = queue.list()
            queue.complete(queue.claim(jobs[0]["job_id"])["job_id"])
            queue.complete(queue.claim(jobs[1]["job_id"])["job_id"])
            queue.fail(queue.claim(jobs[3]["job_id"])["job_id"], "retry")
            queue.claim(jobs[4]["job_id"])
            old = (watcher.datetime.now(watcher.timezone.utc) - watcher.timedelta(days=91)).isoformat()
            with sqlite3.connect(database) as connection:
                connection.execute("UPDATE ingestion_jobs SET completed_at=? WHERE job_key=?", (old, jobs[0]["job_id"]))
            self.assertEqual(queue.prune_completed(90), 1)
            remaining = {job["agent"]: job["status"] for job in queue.list()}
            self.assertEqual(remaining, {"recent-completed": "completed", "pending": "pending", "failed": "failed", "active": "in_flight"})
            self.assertEqual(queue.prune_completed(0), 0)

    def test_ingestion_queue_preserves_same_agent_order(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = watcher.IngestionQueue(Path(directory) / "queue.sqlite3")
            source = Path(directory) / "IRFS.json"
            for suffix in ("000", "001"):
                episode = {"episode_id": f"123e4567-e89b-12d3-a456-426614174{suffix}", "recorded_at": "2026-01-01T00:00:00Z", "category": "workflow", "procedure": "Prefer primary sources", "result": "worked"}
                queue.enqueue(source, "agent-a", episode)
            jobs = queue.list()
            self.assertEqual([job["job_id"] for job in queue.ready(0)], [jobs[0]["job_id"]])
            self.assertIsNone(queue.claim(jobs[1]["job_id"]))
            queue.complete(queue.claim(jobs[0]["job_id"])["job_id"])
            self.assertEqual(queue.ready(0)[0]["job_id"], jobs[1]["job_id"])

    def test_failed_delivery_stays_queued_and_retries_without_file_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "agents"
            episode = {"episode_id": "123e4567-e89b-12d3-a456-426614174000", "recorded_at": "2026-01-01T00:00:00Z", "category": "verification", "procedure": "Prefer primary sources", "result": "worked"}
            irfs, _ = make_agent(root, "agent-a", [episode])
            attempts = []

            async def flaky(agent, value):
                attempts.append(agent)
                if len(attempts) == 1:
                    raise RuntimeError("temporary")

            database = Path(directory) / "queue.sqlite3"
            service = watcher.Watcher(root, database, flaky)
            service.process(irfs)
            self.assertEqual(attempts, [])  # Filesystem processing validates/enqueues only.
            queued = service.store.list()[0]
            with self.assertRaises(RuntimeError):
                service.deliver(service.store.claim(queued["job_id"]))
            failed = watcher.IngestionQueue(database, recover_in_flight=False).list()[0]
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["attempt_count"], 1)
            service.deliver(service.store.claim(failed["job_id"]))
            completed = service.store.list()[0]
            self.assertEqual(completed["status"], "completed")
            self.assertEqual(completed["attempt_count"], 2)

    def test_ingestion_worker_limit_leaves_excess_jobs_visibly_pending(self):
        with tempfile.TemporaryDirectory() as directory:
            root, database = Path(directory) / "agents", Path(directory) / "queue.sqlite3"
            active_count, peak, guard = [0], [0], threading.Lock()

            async def slow_sender(agent, episode):
                with guard:
                    active_count[0] += 1
                    peak[0] = max(peak[0], active_count[0])
                time.sleep(0.05)
                with guard:
                    active_count[0] -= 1

            service = watcher.Watcher(root, database, slow_sender, worker_limit=2)
            for index, agent in enumerate(("agent-a", "agent-b", "agent-c")):
                episode = {"episode_id": f"123e4567-e89b-12d3-a456-42661417400{index}", "recorded_at": "2026-01-01T00:00:00Z", "category": "verification", "procedure": "Prefer primary sources", "result": "worked"}
                irfs, _ = make_agent(root, agent, [episode])
                service.process(irfs)
            running = []
            with ThreadPoolExecutor(max_workers=2) as pool:
                service.start_ready(pool, running)
                self.assertEqual(len(running), 2)
                self.assertEqual(sum(job["status"] == "pending" for job in service.store.list()), 1)
                for future in running:
                    future.result()
                service.start_ready(pool, running)
                for future in running:
                    future.result()
            self.assertEqual(peak[0], 2)
            self.assertTrue(all(job["status"] == "completed" for job in service.store.list()))

    def test_status_cli_needs_no_credentials_and_shows_jobs_and_files(self):
        with tempfile.TemporaryDirectory() as directory:
            database, source = Path(directory) / "queue.sqlite3", Path(directory) / "IRFS.json"
            queue = watcher.IngestionQueue(database)
            for index, agent in enumerate(("pending-agent", "failed-agent", "active-agent", "done-agent")):
                episode = {"episode_id": f"123e4567-e89b-12d3-a456-42661417401{index}", "recorded_at": "2026-01-01T00:00:00Z", "category": "verification", "procedure": "Prefer primary sources", "result": "worked"}
                queue.enqueue(source, agent, episode)
            jobs = queue.list()
            queue.fail(queue.claim(jobs[1]["job_id"])["job_id"], "temporary failure")
            queue.claim(jobs[2]["job_id"])
            queue.complete(queue.claim(jobs[3]["job_id"])["job_id"])
            environment = {"PATH": os.environ.get("PATH", ""), "INGESTION_QUEUE_FILE": str(database), "PYTHON_DOTENV_DISABLED": "1"}
            result = subprocess.run([sys.executable, str(HERE / "watcher.py"), "--status"], env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            for text in ("pending=1", "in_flight=1", "completed=1", "failed=1", str(source.resolve()), "temporary failure"):
                self.assertIn(text, result.stdout)

    def test_status_script_is_directly_executable_without_service_credentials(self):
        script = ROOT / "scripts" / "ingestion-status.sh"
        self.assertTrue(os.access(script, os.X_OK))
        with tempfile.TemporaryDirectory() as directory:
            environment = {"PATH": os.environ.get("PATH", ""), "INGESTION_QUEUE_FILE": str(Path(directory) / "queue.sqlite3"), "PYTHON_DOTENV_DISABLED": "1"}
            result = subprocess.run([str(script)], env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("pending=0", result.stdout)

    def test_routes_each_graph_record_only_to_its_explicit_namespace(self):
        records = [
            {"kind": "node", "id": "a", "properties": {"group_id": "operational-memory-agent-a"}},
            {"kind": "node", "id": "b", "properties": {"group_id": "operational-memory-agent-b"}},
            {"kind": "node", "id": "x", "properties": {"group_id": "unrelated-agent-a"}},
            {"kind": "relationship", "id": "cross", "properties": {"group_id": ["operational-memory-agent-a", "operational-memory-agent-b"]}},
        ]
        self.assertEqual(watcher.group_id("agent-a"), "operational-memory-agent-a")
        self.assertNotIn(":", watcher.group_id("agent-a"))
        routes = monitor.route_changes(records, [], {"agent-a", "agent-b"})
        self.assertEqual([record["id"] for record in routes["agent-a"]["changed_records"]], ["a"])
        self.assertEqual([record["id"] for record in routes["agent-b"]["changed_records"]], ["b"])
        self.assertNotIn("cross", json.dumps(routes))

    def test_cursor_is_committed_only_after_reconciliation(self):
        with tempfile.TemporaryDirectory() as directory:
            cursor = Path(directory) / "cursor.json"
            records = [{"kind": "node", "id": "a", "properties": {"group_id": "operational-memory-agent-a"}}]
            changed, removed, current = monitor.changed_records(records, cursor, {"agent-a"})
            self.assertEqual(len(changed), 1)
            self.assertFalse(cursor.exists())
            # A failed reconciliation leaves the same work discoverable.
            self.assertEqual(len(monitor.changed_records(records, cursor, {"agent-a"})[0]), 1)
            monitor.commit_cursor(current, cursor)
            self.assertEqual(monitor.changed_records(records, cursor, {"agent-a"})[0], [])

    def test_agent_job_runner_serializes_same_agent_and_parallelizes_different_agents(self):
        jobs = monitor.AgentJobRunner(max_workers=4)
        active, peak, overlap = {}, {"same": 0}, threading.Event()
        guard = threading.Lock()

        def work(agent, delay):
            with guard:
                active[agent] = active.get(agent, 0) + 1
                peak[agent] = max(peak.get(agent, 0), active[agent])
                if sum(active.values()) > 1:
                    overlap.set()
            time.sleep(delay)
            with guard:
                active[agent] -= 1

        try:
            same = [jobs.pool.submit(jobs._run, "same", work, 0.05) for _ in range(2)]
            for future in same:
                future.result()
            jobs.run({"agent-a": 0.05, "agent-b": 0.05}, work)
            self.assertEqual(peak["same"], 1)
            self.assertTrue(overlap.is_set())
        finally:
            jobs.close()


class PacketIsolationTests(unittest.TestCase):
    def test_invoke_uses_only_own_packet_directory_and_removes_neo4j_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, packet_a = make_agent(root, "agent-a")
            make_agent(root, "agent-b")
            captured = {}

            def fake_run(command, **kwargs):
                captured.update(command=command, **kwargs)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            old = os.environ.get("NEO4J_PASSWORD")
            os.environ["NEO4J_PASSWORD"] = "not-forwarded"
            try:
                monitor.invoke("agent-a", {"changed_records": [], "removed_record_keys": ["node:a"]}, root, fake_run)
            finally:
                if old is None:
                    os.environ.pop("NEO4J_PASSWORD", None)
                else:
                    os.environ["NEO4J_PASSWORD"] = old
            self.assertEqual(captured["cwd"], packet_a.parent.resolve())
            self.assertNotIn("NEO4J_PASSWORD", captured["env"])
            prompt = captured["command"][-1]
            self.assertIn('"agent": "agent-a"', prompt)
            self.assertNotIn("agent-b", prompt)

    def test_invalid_reconciler_packet_is_rolled_back(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, packet = make_agent(root, "agent-a")
            original = packet.read_bytes()

            def bad_run(command, **kwargs):
                data = json.loads(packet.read_text())
                data["procedures"] = [{"id": "x", "category": "workflow", "procedure": "Persist valuation notes", "result": "worked"}]
                packet.write_text(json.dumps(data))
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with self.assertRaisesRegex(ValueError, "firewall"):
                monitor.invoke("agent-a", {"changed_records": [], "removed_record_keys": []}, root, bad_run)
            self.assertEqual(packet.read_bytes(), original)

    def test_packet_metadata_uses_machine_ids_and_iso_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, packet = make_agent(root, "agent-a")
            valid = json.loads(packet.read_text())
            valid["procedures"] = [{"id": "123e4567-e89b-12d3-a456-426614174000", "category": "workflow", "procedure": "Retry after 30 seconds", "result": "worked"}]
            valid["sync"] = {"last_observed_at": "2026-01-01T00:00:00Z", "status": "reconciled", "evidence_ids": ["123e4567-e89b-12d3-a456-426614174001"]}
            packet.write_text(json.dumps(valid))
            monitor.validate_packet(packet, "agent-a")
            for field, value in (("id", "ACME-result"), ("evidence_ids", ["prior-findings"]), ("last_observed_at", "last quarter")):
                with self.subTest(field=field):
                    data = copy.deepcopy(valid)
                    if field == "id":
                        data["procedures"][0]["id"] = value
                    else:
                        data["sync"][field] = value
                    packet.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        monitor.validate_packet(packet, "agent-a")

    def test_launchers_reject_traversal_agent_names(self):
        for script in (ROOT / "scripts" / "research-agent.sh", ROOT / "Packeteer_Subagent" / "scripts" / "packeteer.sh"):
            with self.subTest(script=script):
                result = subprocess.run(["bash", str(script), "../equity-fundamentals"], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn("Unknown agent", result.stderr)

    def test_all_repository_packets_are_operational_and_workspaces_remain_isolated(self):
        agents = monitor.known_agents(ROOT / "example_subagents")
        self.assertEqual(len(agents), 10)
        for agent in agents:
            workspace = ROOT / "example_subagents" / agent
            self.assertEqual({path.name for path in workspace.iterdir()}, {".pi", "expertise"})
            monitor.validate_packet(workspace / "expertise" / "packet" / "packet.json", agent)
            watcher.validate_irfs(workspace / "expertise" / "irfs" / "IRFS.json", ROOT / "example_subagents")


if __name__ == "__main__":
    unittest.main()
