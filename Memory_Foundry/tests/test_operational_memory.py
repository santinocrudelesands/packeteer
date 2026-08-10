import copy
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import packeteer_monitor as monitor
import watcher

EPISODE = {
    "episode_id": "123e4567-e89b-12d3-a456-426614174000",
    "recorded_at": "2026-01-01T00:00:00Z",
    "category": "verification",
    "procedure": {
        "name": "Verify source provenance before extraction",
        "definition": "Confirm that the selected source is authoritative and current before using it.",
        "applies_when": ["collecting source material"],
        "avoid_when": ["the authoritative source is unavailable"],
        "steps": ["Open the authoritative source", "Check its publication date", "Record the verification result"],
    },
    "result": "worked",
    "action_taken": "Opened the authoritative document and checked its publication date",
    "error_encountered": "none",
    "lesson": "Check document provenance before extracting information",
    "prevention": "Record the source date during collection",
}
FORBIDDEN = {"ticker", "company", "price", "valuation", "thesis", "recommendation", "forecast",
             "source_text", "financial_metric"}
MIRROR_PROVENANCE = {
    "source": "mirror",
    "writer": "agent-a-mirror",
    "run_id": "123e4567-e89b-12d3-a456-426614174010",
    "evaluation_id": "123e4567-e89b-12d3-a456-426614174011",
}
MIRROR_EPISODE = {**EPISODE, "provenance": MIRROR_PROVENANCE}


def make_agent(root, name, episodes=None):
    irfs = root / name / "expertise" / "irfs" / "IRFS.json"
    packet = root / name / "expertise" / "packet" / "packet.json"
    irfs.parent.mkdir(parents=True)
    for directory in ("outbox", "processed", "rejected"):
        (irfs.parent / directory).mkdir()
    packet.parent.mkdir(parents=True)
    irfs.write_text(json.dumps({"schema_version": 2, "subagent_name": name, "episodes": episodes or []}))
    packet.write_text(json.dumps({
        "schema_version": 2, "subagent_name": name, "memory_policy": "operational-only", "procedures": [],
        "sync": {"last_observed_at": None, "status": "never-reconciled", "evidence_ids": []},
    }))
    return irfs, packet


def write_event(root, agent, episode=EPISODE, suffix=".json"):
    path = root / agent / "expertise" / "irfs" / "outbox" / f"{episode['episode_id']}{suffix}"
    schema_version = 3 if "provenance" in episode else 2
    path.write_text(json.dumps({"schema_version": schema_version, "subagent_name": agent, "episode": episode}))
    return path


class Result:
    def __init__(self, rows=None, single=True):
        self.rows = rows or []
        self.value = self.rows[0] if self.rows and single else None

    def consume(self):
        return self

    def single(self):
        return self.value

    def data(self):
        return self.rows


class MemorySession:
    def __init__(self, graph):
        self.graph = graph

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass

    def run(self, query, **params):
        self.graph.queries.append((query, params))
        if query in watcher.SCHEMA_QUERIES:
            return Result()
        if query == watcher.WRITE_EPISODE_QUERY:
            slug, episode_id = params["agent_slug"], params["episode_id"]
            existing = self.graph.episodes.get(episode_id)
            if existing and (existing["agent_slug"] != slug
                             or existing["content_digest"] != params["content_digest"]):
                return Result()
            self.graph.agents[slug] = {
                "slug": slug, "display_name": params["display_name"], "group_id": params["group_id"],
            }
            if not existing:
                self.graph.episodes[episode_id] = {
                    key: params[key] for key in ("episode_id", "agent_slug", "group_id", "content_digest", "category", "result", "action_taken", "error_encountered", "lesson", "prevention", "provenance_source", "provenance_writer", "provenance_run_id", "provenance_evaluation_id", "recorded_at")
                }
            key = params["procedure_key"]
            self.graph.procedures[key] = {
                "procedure_key": key,
                "name": params["procedure_name"],
                "definition": params["procedure_definition"],
                "applies_when": params["procedure_applies_when"],
                "avoid_when": params["procedure_avoid_when"],
                "steps": params["procedure_steps"],
                "allowed": True,
            }
            self.graph.recorded.add((slug, episode_id))
            self.graph.observed.add((episode_id, key))
            return Result([{"episode_id": episode_id}])
        if query == monitor.PACKET_QUERY:
            rows = []
            for slug, episode_id in self.graph.recorded:
                episode = self.graph.episodes[episode_id]
                if slug != params["agent_slug"] or episode["group_id"] != params["group_id"]:
                    continue
                for observed_id, key in self.graph.observed:
                    if observed_id == episode_id:
                        procedure = self.graph.procedures[key]
                        rows.append({**episode,
                                     "procedure_name": procedure["name"],
                                     "procedure_definition": procedure["definition"],
                                     "procedure_applies_when": procedure["applies_when"],
                                     "procedure_avoid_when": procedure["avoid_when"],
                                     "procedure_steps": procedure["steps"]})
            return Result(sorted(rows, key=lambda row: (row["recorded_at"], row["episode_id"])))
        raise AssertionError(f"unexpected query: {query}")


class MemoryGraph:
    def __init__(self):
        self.agents, self.episodes, self.procedures = {}, {}, {}
        self.recorded, self.observed, self.queries = set(), set(), []

    def session(self, **_kwargs):
        return MemorySession(self)


class ValidationTests(unittest.TestCase):
    def test_rejects_invalid_category_result_and_procedure_before_neo4j(self):
        for field, value in (("category", "research"), ("result", "profitable"),
                             ("procedure", "Remember the valuation"),
                             ("procedure", {"name": "Contains a company price"})):
            with self.subTest(field=field):
                graph, episode = MemoryGraph(), copy.deepcopy(EPISODE)
                episode[field] = value
                with self.assertRaises(ValueError):
                    watcher.write_episode(graph, "agent-a", episode)
                self.assertEqual(graph.queries, [])

    def test_free_text_is_specific_but_still_firewalled(self):
        graph = MemoryGraph()
        invalid = {**EPISODE, "lesson": "The company price was copied from a URL"}
        with self.assertRaises(ValueError):
            watcher.write_episode(graph, "agent-a", invalid)
        self.assertEqual(graph.queries, [])

    def test_closed_irfs_schema_and_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            irfs, _ = make_agent(root, "agent-a", [EPISODE])
            self.assertEqual(watcher.validate_irfs(irfs, root)["episodes"], [EPISODE])
            data = json.loads(irfs.read_text())
            data["episodes"][0]["ticker"] = "ACME"
            irfs.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "closed operational"):
                watcher.validate_irfs(irfs, root)

    def test_reconciler_never_clears_invalid_or_uningested_irfs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            irfs, _ = make_agent(root, "agent-a", [EPISODE])
            self.assertFalse(monitor.clear_irfs("agent-a", root, set()))
            self.assertEqual(json.loads(irfs.read_text())["episodes"], [EPISODE])
            self.assertTrue(monitor.clear_irfs("agent-a", root, {EPISODE["episode_id"]}))
            self.assertEqual(json.loads(irfs.read_text())["episodes"], [])

            invalid = copy.deepcopy(EPISODE)
            invalid["procedure"] = "not a procedure object"
            irfs.write_text(json.dumps({"schema_version": 2, "subagent_name": "agent-a", "episodes": [invalid]}))
            self.assertFalse(monitor.clear_irfs("agent-a", root, {invalid["episode_id"]}))
            self.assertEqual(json.loads(irfs.read_text())["episodes"][0]["procedure"], "not a procedure object")


class OutboxTests(unittest.TestCase):
    def test_partial_unready_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_agent(root, "agent-a")
            temporary = write_event(root, "agent-a", suffix=".json.tmp")
            temporary.write_text('{"schema_version": 2')
            self.assertEqual(watcher.discover_outbox(root), [])

    def test_valid_and_invalid_events_are_handled_independently_with_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_agent(root, "agent-a")
            valid = write_event(root, "agent-a")
            invalid_episode = {**EPISODE, "episode_id": "123e4567-e89b-12d3-a456-426614174001", "category": "research"}
            invalid = write_event(root, "agent-a", invalid_episode)
            service = watcher.Watcher(root, root / "queue.sqlite3", sender=lambda *_: None)
            service.process(invalid)
            service.process(valid)
            self.assertEqual([job["episode_id"] for job in service.store.list()], [EPISODE["episode_id"]])
            report = next((root / "agent-a" / "expertise" / "irfs" / "rejected").glob("*.rejection.json"))
            rejection = json.loads(report.read_text())
            self.assertEqual(rejection["episode_id"], invalid_episode["episode_id"])
            self.assertEqual(rejection["field"], "category")
            self.assertIn("invalid operational category", rejection["reason"])
            self.assertTrue(invalid.exists())

    def test_v3_mirror_event_requires_valid_closed_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_agent(root, "agent-a")
            event = write_event(root, "agent-a", MIRROR_EPISODE)
            validated = watcher.validate_event(event, root)
            self.assertEqual(validated["episode"]["provenance"], MIRROR_PROVENANCE)
            bad = copy.deepcopy(MIRROR_EPISODE)
            bad["provenance"]["evaluation_id"] = None
            invalid = write_event(root, "agent-a", bad)
            with self.assertRaisesRegex(ValueError, "evaluation_id"):
                watcher.validate_event(invalid, root)

    def test_duplicate_event_is_sqlite_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_agent(root, "agent-a")
            event = write_event(root, "agent-a")
            service = watcher.Watcher(root, root / "queue.sqlite3", sender=lambda *_: None)
            service.process(event)
            service.process(event)
            self.assertEqual(len(service.store.list()), 1)
            job = service.store.list()[0]
            service.store.complete(job["job_id"])
            with sqlite3.connect(service.store.path) as connection:
                connection.execute("DELETE FROM ingestion_jobs")  # Simulate completed-job retention pruning.
            service.process(event)
            self.assertEqual(service.store.list(), [])

    def test_legacy_valid_entry_survives_invalid_sibling(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            invalid = {**EPISODE, "episode_id": "123e4567-e89b-12d3-a456-426614174001", "lesson": "Remember the stock price"}
            irfs, _ = make_agent(root, "agent-a", [invalid, EPISODE])
            service = watcher.Watcher(root, root / "queue.sqlite3", sender=lambda *_: None)
            service.process(irfs)
            self.assertEqual([job["episode_id"] for job in service.store.list()], [EPISODE["episode_id"]])
            reports = list((irfs.parent / "rejected").glob("*.rejection.json"))
            self.assertEqual(len(reports), 1)
            self.assertEqual(json.loads(reports[0].read_text())["field"], "lesson")
            self.assertEqual(len(json.loads(irfs.read_text())["episodes"]), 2)

    def test_reconciliation_archives_only_content_confirmed_events(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_agent(root, "agent-a")
            confirmed = write_event(root, "agent-a")
            other_episode = {**EPISODE, "episode_id": "123e4567-e89b-12d3-a456-426614174001"}
            unconfirmed = write_event(root, "agent-a", other_episode)
            ingested = {EPISODE["episode_id"]: monitor.digest(EPISODE)}
            archived = monitor.archive_outbox("agent-a", root, ingested)
            self.assertEqual([path.name for path in archived], [confirmed.name])
            self.assertFalse(confirmed.exists())
            self.assertTrue((confirmed.parent.parent / "processed" / confirmed.name).exists())
            self.assertTrue(unconfirmed.exists())

    def test_returned_digest_archives_when_neo4j_normalizes_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_agent(root, "agent-a")
            event = write_event(root, "agent-a")
            graph = MemoryGraph()
            watcher.write_episode(graph, "agent-a", EPISODE)
            graph.episodes[EPISODE["episode_id"]]["recorded_at"] = "2026-01-01T00:00:00+00:00"
            monitor.reconcile_agent(graph, "agent-a", root)
            self.assertFalse(event.exists())
            self.assertTrue((event.parent.parent / "processed" / event.name).exists())

    def test_legacy_graph_row_safely_normalizes_equivalent_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_agent(root, "agent-a")
            event = write_event(root, "agent-a")
            graph = MemoryGraph()
            watcher.write_episode(graph, "agent-a", EPISODE)
            stored = graph.episodes[EPISODE["episode_id"]]
            stored.pop("content_digest")
            stored["recorded_at"] = "2026-01-01T00:00:00+00:00"
            monitor.reconcile_agent(graph, "agent-a", root)
            self.assertFalse(event.exists())
            self.assertTrue((event.parent.parent / "processed" / event.name).exists())

    def test_legacy_reconciliation_removes_only_confirmed_valid_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            invalid = {**EPISODE, "episode_id": "123e4567-e89b-12d3-a456-426614174001", "procedure": "invalid"}
            unprocessed = {**EPISODE, "episode_id": "123e4567-e89b-12d3-a456-426614174002"}
            irfs, _ = make_agent(root, "agent-a", [EPISODE, invalid, unprocessed])
            self.assertTrue(monitor.clear_irfs(
                "agent-a", root, {EPISODE["episode_id"]: monitor.digest(EPISODE)}
            ))
            self.assertEqual(json.loads(irfs.read_text())["episodes"], [invalid, unprocessed])


class GraphTests(unittest.TestCase):
    def test_schema_and_ingestion_are_idempotent(self):
        graph = MemoryGraph()
        watcher.ensure_schema(graph)
        watcher.ensure_schema(graph)
        watcher.write_episode(graph, "agent-a", EPISODE)
        watcher.write_episode(graph, "agent-a", EPISODE)
        self.assertEqual((len(graph.agents), len(graph.episodes), len(graph.procedures)), (1, 1, 1))
        self.assertEqual((len(graph.recorded), len(graph.observed)), (1, 1))
        self.assertEqual({query for query, _ in graph.queries[:5]}, set(watcher.SCHEMA_QUERIES))

    def test_group_ownership_catalog_scope_and_forbidden_properties(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", EPISODE)
        self.assertEqual(graph.agents["agent-a"]["group_id"], "operational-memory-agent-a")
        self.assertEqual(graph.episodes[EPISODE["episode_id"]]["group_id"], "operational-memory-agent-a")
        self.assertNotIn("group_id", next(iter(graph.procedures.values())))
        for properties in (*graph.agents.values(), *graph.episodes.values(), *graph.procedures.values()):
            self.assertFalse(FORBIDDEN & set(properties))

    def test_episode_id_cannot_be_reassigned_to_another_agent(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", EPISODE)
        with self.assertRaisesRegex(ValueError, "another agent"):
            watcher.write_episode(graph, "agent-b", EPISODE)
        self.assertNotIn(("agent-b", EPISODE["episode_id"]), graph.recorded)

    def test_episode_id_cannot_mutate_existing_content(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", EPISODE)
        changed = {**EPISODE, "lesson": "Use a different operational process"}
        with self.assertRaisesRegex(ValueError, "different content"):
            watcher.write_episode(graph, "agent-a", changed)
        self.assertEqual(graph.episodes[EPISODE["episode_id"]]["lesson"], EPISODE["lesson"])

    def test_shared_procedure_does_not_break_packet_isolation(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", EPISODE)
        other = {**EPISODE, "episode_id": "123e4567-e89b-12d3-a456-426614174001", "result": "failed", "error_encountered": "The validation step failed"}
        watcher.write_episode(graph, "agent-b", other)
        self.assertEqual(len(graph.procedures), 1)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, packet_a = make_agent(root, "agent-a")
            _, packet_b = make_agent(root, "agent-b")
            monitor.reconcile_once(graph, root)
            data_a, data_b = json.loads(packet_a.read_text()), json.loads(packet_b.read_text())
        self.assertEqual([episode["result"] for episode in data_a["procedures"][0]["episodes"]], ["worked"])
        self.assertEqual([episode["result"] for episode in data_b["procedures"][0]["episodes"]], ["failed"])
        query, params = next((query, params) for query, params in graph.queries if query == monitor.PACKET_QUERY)
        self.assertIn("MATCH (a:Agent", query)
        self.assertIn("e.group_id = $group_id", query)
        self.assertEqual(params["group_id"], "operational-memory-agent-a")

    def test_packet_groups_same_rich_procedure_and_retains_each_episode(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", EPISODE)
        second = {**EPISODE,
                  "episode_id": "123e4567-e89b-12d3-a456-426614174001",
                  "result": "failed",
                  "error_encountered": "The validation step failed",
                  "lesson": "Check the output before continuing",
                  "prevention": "Run the validation check before saving"}
        watcher.write_episode(graph, "agent-a", second)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, packet = make_agent(root, "agent-a")
            monitor.reconcile_once(graph, root)
            data = json.loads(packet.read_text())
            self.assertEqual(len(data["procedures"]), 1)
            self.assertEqual(len(data["procedures"][0]["episodes"]), 2)
            self.assertEqual(data["sync"]["evidence_ids"], [EPISODE["episode_id"], second["episode_id"]])
            index = packet.parent / "packet-index.json"
            index_data = monitor.validate_packet_index(index, "agent-a")
            self.assertEqual(index_data["procedures"][0]["id"], data["procedures"][0]["id"])
            self.assertEqual(index_data["procedures"][0]["episode_count"], 2)
            self.assertEqual(monitor.validate_packet(packet, "agent-a")["schema_version"], 3)
            self.assertTrue(packet.is_symlink())
            self.assertEqual(packet.resolve().parent, index.resolve().parent)

    def test_resolved_snapshot_stays_coherent_across_generation_switch(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", EPISODE)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, packet = make_agent(root, "agent-a")
            monitor.reconcile_once(graph, root)
            snapshot = monitor.resolve_packet_snapshot(packet.parent)
            old_packet = json.loads((snapshot / "packet.json").read_text())

            second = {**EPISODE, "episode_id": "123e4567-e89b-12d3-a456-426614174001"}
            watcher.write_episode(graph, "agent-a", second)
            monitor.reconcile_once(graph, root)

            old_index = json.loads((snapshot / "packet-index.json").read_text())
            self.assertNotEqual(snapshot, monitor.resolve_packet_snapshot(packet.parent))
            self.assertEqual(old_packet["sync"]["evidence_ids"], [EPISODE["episode_id"]])
            self.assertEqual(old_index["procedures"][0]["episode_count"], 1)
            self.assertEqual(old_packet["procedures"][0]["id"], old_index["procedures"][0]["id"])

    def test_packet_pair_stays_on_old_generation_when_switch_fails(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", EPISODE)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, packet = make_agent(root, "agent-a")
            monitor.reconcile_once(graph, root)
            index = packet.parent / "packet-index.json"
            old_targets = (packet.resolve(), index.resolve())
            second = {**EPISODE, "episode_id": "123e4567-e89b-12d3-a456-426614174001"}
            watcher.write_episode(graph, "agent-a", second)
            real_replace = monitor.os.replace
            def fail_switch(source, destination):
                if Path(source).name.startswith(".current."):
                    raise OSError("simulated interruption")
                return real_replace(source, destination)
            with mock.patch.object(monitor.os, "replace", side_effect=fail_switch), self.assertRaises(OSError):
                monitor.reconcile_once(graph, root)
            self.assertEqual((packet.resolve(), index.resolve()), old_targets)
            monitor.validate_packet(packet, "agent-a")
            monitor.validate_packet_index(index, "agent-a")

    def test_mirror_provenance_survives_graph_and_packet_reconciliation(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", MIRROR_EPISODE)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, packet = make_agent(root, "agent-a")
            monitor.reconcile_once(graph, root)
            episode = json.loads(packet.read_text())["procedures"][0]["episodes"][0]
            self.assertEqual(episode["provenance"], MIRROR_PROVENANCE)
            self.assertEqual(monitor.validate_packet(packet, "agent-a")["schema_version"], 3)

    def test_packet_generation_has_no_graphiti_or_model_dependency(self):
        graph = MemoryGraph()
        watcher.write_episode(graph, "agent-a", EPISODE)
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(sys.modules, {"graphiti_core": None}):
            root = Path(directory)
            _, packet = make_agent(root, "agent-a")
            monitor.reconcile_once(graph, root)
            self.assertEqual(monitor.validate_packet(packet, "agent-a")["sync"]["status"], "reconciled")


class RepositoryExamplesTests(unittest.TestCase):
    def test_pointer_browser_preserves_host_destination_policy(self):
        source = (ROOT / "example_subagents/pointer/.pi/extensions/agent-browser/index.ts").read_text()
        self.assertIn("env: process.env", source)
        self.assertNotIn("delete browserEnv.AGENT_BROWSER_ALLOWED_DOMAINS", source)

    def test_janitors_use_canonical_rich_procedure_identity(self):
        import importlib.util
        procedure = EPISODE["procedure"]
        for relative in ("cleanup-crew/add-janitor/scripts/neo4j_common.py",
                         "cleanup-crew/merge-janitor/scripts/neo4j_common.py"):
            spec = importlib.util.spec_from_file_location("janitor_common", ROOT / relative)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.procedure_key(procedure), watcher.procedure_key(procedure))

    def test_examples_still_match_closed_operational_schemas(self):
        root = ROOT / "example_subagents"
        agents = monitor.known_agents(root)
        self.assertTrue(agents)
        self.assertEqual(agents, sorted(agents))
        for agent in agents:
            legacy_irfs = root / agent / "expertise" / "irfs" / "IRFS.json"
            if legacy_irfs.exists():
                watcher.validate_irfs(legacy_irfs, root)
            packet = root / agent / "expertise" / "packet" / "packet.json"
            monitor.validate_packet(packet, agent)
            monitor.validate_packet_index(packet.parent / "packet-index.json", agent)


if __name__ == "__main__":
    unittest.main()
