import asyncio
import copy
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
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
                    with self.assertRaisesRegex(ValueError, "firewall"):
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


class DedupAndRoutingTests(unittest.TestCase):
    def test_dedup_and_pending_queue_are_durable_and_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            state_file = Path(directory) / "forwarded-digests.json"
            episode = {"episode_id": "123e4567-e89b-12d3-a456-426614174000", "recorded_at": "2026-01-01T00:00:00Z", "category": "verification", "procedure": "Prefer primary sources", "result": "worked"}
            store = watcher.DedupStore(state_file)
            self.assertTrue(store.enqueue("agent-a", episode))
            pending = watcher.DedupStore(state_file).pending()
            self.assertEqual(len(pending), 1)
            store.complete(pending[0]["key"])
            self.assertFalse(watcher.DedupStore(state_file).enqueue("agent-a", episode))
            self.assertTrue(store.enqueue("agent-b", episode))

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

            service = watcher.Watcher(root, Path(directory) / "queue.json", flaky)
            service.process(irfs)
            job = service.store.pending()[0]
            service.store.claim(job["key"])
            with self.assertRaises(RuntimeError):
                service.deliver(job)
            self.assertEqual(len(watcher.DedupStore(Path(directory) / "queue.json").pending()), 1)
            service.store.claim(job["key"])
            service.deliver(job)
            self.assertEqual(service.store.pending(), [])

    def test_routes_each_graph_record_only_to_its_explicit_namespace(self):
        records = [
            {"kind": "node", "id": "a", "properties": {"group_id": "operational-memory:agent-a"}},
            {"kind": "node", "id": "b", "properties": {"group_id": "operational-memory:agent-b"}},
            {"kind": "node", "id": "x", "properties": {"group_id": "unrelated:agent-a"}},
            {"kind": "relationship", "id": "cross", "properties": {"group_id": ["operational-memory:agent-a", "operational-memory:agent-b"]}},
        ]
        routes = monitor.route_changes(records, [], {"agent-a", "agent-b"})
        self.assertEqual([record["id"] for record in routes["agent-a"]["changed_records"]], ["a"])
        self.assertEqual([record["id"] for record in routes["agent-b"]["changed_records"]], ["b"])
        self.assertNotIn("cross", json.dumps(routes))

    def test_cursor_is_committed_only_after_reconciliation(self):
        with tempfile.TemporaryDirectory() as directory:
            cursor = Path(directory) / "cursor.json"
            records = [{"kind": "node", "id": "a", "properties": {"group_id": "operational-memory:agent-a"}}]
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
