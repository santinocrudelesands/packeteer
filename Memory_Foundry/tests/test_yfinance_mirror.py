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
PROMPT = ROOT / "example_subagents" / "yfinance" / ".pi" / "agents" / "mirror-system.md"


class YfinanceMirrorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.run = self.root / "database" / "yfinance" / str(uuid.uuid4())
        self.run.mkdir(parents=True)
        self.outbox = self.root / "agents" / "yfinance" / "expertise" / "irfs" / "outbox"
        self.outbox.mkdir(parents=True)
        self.run_id = str(uuid.uuid4())
        self.evaluation_id = str(uuid.uuid4())
        self.request = ["compare AAPL", "--model", "example/value", "line one\nline two"]
        self.manifest = self.run / "run-manifest.json"
        self.manifest.write_text(json.dumps({
            "run_id": self.run_id,
            "evaluation_id": self.evaluation_id,
            "primary_exit_status": 17,
            "request": {"representation": "argv", "argv": self.request},
        }))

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
            })
            return completed

        with mock.patch.object(mirror.subprocess, "run", side_effect=isolated_invoke) as invoke:
            evaluation = mirror.run(
                self.run, self.run_id, self.evaluation_id, self.manifest, PROMPT, self.outbox,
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
        self.assertEqual(observed["evidence_files"], ["analysis.txt", "run-manifest.json"])
        self.assertEqual(args[args.index("--extension") + 1], str(mirror.GONDOLIN))
        self.assertIn("--no-extensions", args)
        self.assertNotIn(str(self.run.resolve()), json.dumps(task))
        self.assertFalse(observed["workspace"].exists())
        self.assertEqual(invoke.call_count, 1)

    def test_failed_judgment_hands_off_valid_operational_v3_lesson(self):
        judgment = {
            "score": 10, "result": "fail", "summary": "No requested output was promoted.", "criteria": [],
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

    def test_evaluation_is_immutable(self):
        self.evaluate()
        with self.assertRaises(FileExistsError):
            self.evaluate()


if __name__ == "__main__":
    unittest.main()
