import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import watcher

spec = importlib.util.spec_from_file_location("yfinance_mirror", ROOT / "scripts" / "yfinance-mirror.py")
mirror = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mirror)


class YfinanceMirrorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.run = self.root / "database" / "yfinance" / str(uuid.uuid4())
        self.run.mkdir(parents=True)
        self.outbox = self.root / "agents" / "yfinance" / "workspace" / "expertise" / "irfs" / "outbox"
        self.outbox.mkdir(parents=True)
        self.run_id = str(uuid.uuid4())
        self.evaluation_id = str(uuid.uuid4())
        self.request = ["compare AAPL", "--model", "example/value", "line one\nline two"]
        self.manifest = self.run / "run-manifest.json"
        self.manifest_data = {
            "run_id": self.run_id,
            "evaluation_id": self.evaluation_id,
            "primary_exit_status": 17,
            "request": {"representation": "argv", "argv": self.request},
            "output": {"promoted_files": []},
        }
        self.manifest.write_text(json.dumps(self.manifest_data))

    def tearDown(self):
        self.temporary.cleanup()

    def evaluate(self, judgment=None):
        judgment = judgment or {
            "score": 88,
            "result": "pass",
            "summary": "The durable note fulfills the request.",
            "criteria": [{"criterion": "requested comparison", "score": 88, "max_score": 100,
                          "evidence": "analysis.txt"}],
        }
        files = []
        for path in sorted(self.run.rglob("*")):
            if path.is_file() and path != self.manifest and "evaluations" not in path.relative_to(self.run).parts:
                content = path.read_bytes()
                files.append({"path": path.relative_to(self.run).as_posix(), "type": "file",
                              "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()})
        self.manifest_data["output"]["promoted_files"] = files
        self.manifest.write_text(json.dumps(self.manifest_data))
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(judgment), stderr="")
        observed = {}

        def isolated_invoke(args, **kwargs):
            workspace = kwargs["cwd"]
            task = json.loads(args[-1])
            evidence = workspace / task["evidence_directory"].removeprefix("/workspace/")
            observed.update({
                "args": args,
                "workspace": workspace,
                "task": task,
                "evidence_files": sorted(str(path.relative_to(evidence)) for path in evidence.rglob("*") if path.is_file()),
                "output_mount_exists": (workspace.parents[1] / "database/yfinance-mirror").is_dir(),
                "template_readme": (workspace / "README.md").read_text(),
            })
            return completed

        with mock.patch.object(mirror.subprocess, "run", side_effect=isolated_invoke) as invoke:
            evaluation = mirror.run(
                self.run, self.run_id, self.evaluation_id, self.manifest, self.outbox,
            )
        return evaluation, invoke, observed

    def test_request_driven_pi_evaluates_only_promoted_directory(self):
        (self.run / "analysis.txt").write_text("arbitrary request-specific output")
        evaluation, invoke, observed = self.evaluate()
        stored = json.loads((self.run / "evaluations" / f"{self.evaluation_id}.json").read_text())
        self.assertEqual((evaluation["result"], stored["score"], stored["primary_exit_status"]), ("pass", 88, 17))
        self.assertEqual(list(self.outbox.glob("*.json")), [])
        args = observed["args"]
        task = observed["task"]
        self.assertEqual(task["original_request"]["argv"], self.request)
        self.assertEqual(task["evidence_directory"], "/workspace/expertise/packet/evidence")
        self.assertEqual((task["run_id"], task["evaluation_id"]), (self.run_id, self.evaluation_id))
        self.assertNotEqual(observed["workspace"], self.run.resolve())
        self.assertIn(ROOT / ".runtime", observed["workspace"].parents)
        self.assertEqual(observed["evidence_files"], ["analysis.txt"])
        self.assertEqual(args[args.index("--extension") + 1], str(mirror.GONDOLIN))
        prompt = Path(args[args.index("--append-system-prompt") + 1])
        self.assertEqual(prompt, observed["workspace"] / ".pi/agents/mirror-system.md")
        self.assertIn("Permanent configuration", observed["template_readme"])
        self.assertTrue(observed["output_mount_exists"])
        self.assertIn("--no-extensions", args)
        self.assertNotIn(str(self.run.resolve()), json.dumps(task))
        self.assertFalse(observed["workspace"].exists())
        self.assertEqual(invoke.call_args.kwargs["timeout"], mirror.DEFAULT_TIMEOUT_SECONDS)
        self.assertEqual(invoke.call_count, 1)

    def test_failed_judgment_hands_off_valid_operational_v3_lesson(self):
        judgment = {
            "score": 10, "result": "fail", "summary": "No requested output was promoted.",
            "criteria": [{"criterion": "requested output", "score": 10, "max_score": 100,
                          "evidence": "promoted file set"}],
            "irfs_feedback": {
                "error_encountered": "Did not create the requested durable output.",
                "lesson": "Check that every requested deliverable exists after promotion.",
                "prevention": "Compare the promoted file list with requested deliverables before completion.",
            },
        }
        evaluation, _, _ = self.evaluate(judgment)
        self.assertEqual(evaluation["result"], "fail")
        event_path = next(self.outbox.glob("*.json"))
        event = watcher.validate_event(event_path, self.root / "agents")
        self.assertEqual(event["episode"]["provenance"], {
            "source": "mirror", "writer": "yfinance-mirror", "run_id": self.run_id,
            "evaluation_id": self.evaluation_id,
        })
        self.assertNotIn("AAPL", event_path.read_text())
        self.assertEqual(event["schema_version"], 3)

    def test_evaluation_retry_is_idempotent(self):
        first, _, _ = self.evaluate()
        second, invoke, _ = self.evaluate()
        self.assertEqual(first, second)
        self.assertEqual(invoke.call_count, 0)

    def test_manifest_tampering_is_rejected_before_pi(self):
        (self.run / "analysis.txt").write_text("original")
        self.evaluate()
        (self.run / "evaluations" / f"{self.evaluation_id}.json").unlink()
        (self.run / "analysis.txt").write_text("tampered")
        with mock.patch.object(mirror.subprocess, "run") as invoke, self.assertRaisesRegex(ValueError, "manifest"):
            mirror.run(self.run, self.run_id, self.evaluation_id, self.manifest, self.outbox)
        invoke.assert_not_called()

    def test_timeout_is_bounded_and_diagnostic(self):
        with mock.patch.object(mirror.subprocess, "run", side_effect=subprocess.TimeoutExpired("pi", 2)) as invoke:
            with self.assertRaisesRegex(RuntimeError, "mirror Pi timed out after 2 seconds"):
                mirror.run(self.run, self.run_id, self.evaluation_id, self.manifest, self.outbox, timeout=2)
        self.assertEqual(invoke.call_args.kwargs["timeout"], 2)

    def test_strict_criteria_totals_and_result_semantics(self):
        for judgment in (
            {"score": 80, "result": "pass", "summary": "ok", "criteria": [
                {"criterion": "x", "score": 79, "max_score": 100, "evidence": "a"}]},
            {"score": 60, "result": "pass", "summary": "ok", "criteria": [
                {"criterion": "x", "score": 60, "max_score": 100, "evidence": "a"}]},
        ):
            with self.subTest(judgment=judgment), self.assertRaises(ValueError):
                self.evaluate(judgment)


if __name__ == "__main__":
    unittest.main()
