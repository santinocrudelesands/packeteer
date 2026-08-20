import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import watcher


class ResearchAgentLauncherTests(unittest.TestCase):
    def test_nonzero_primary_still_promotes_and_mirrors_yfinance(self):
        run_id = str(uuid.uuid4())
        run_dir = ROOT / "database" / "yfinance" / run_id
        outbox = ROOT / "example_subagents" / "yfinance" / "Workspace" / "expertise" / "irfs" / "outbox"
        with tempfile.TemporaryDirectory() as directory:
            tools = Path(directory)
            (tools / "pi").write_text("""#!/usr/bin/env bash
set -eu
if printf '%s\n' "$@" | grep -qx 'yfinance-mirror'; then
  printf '%s\n' '{"score":25,"result":"fail","summary":"Requested analysis is incomplete.","criteria":[{"criterion":"requested analysis","score":25,"max_score":100,"evidence":"analysis.txt"}],"irfs_feedback":{"error_encountered":"Did not complete the requested analysis.","lesson":"Check each requested analysis component before completion.","prevention":"Compare the promoted output with the requested components."}}'
  exit 0
fi
run_root=$(cd ../../.. && pwd)
mkdir -p "$run_root/database/yfinance"
printf 'partial durable output\n' > "$run_root/database/yfinance/analysis.txt"
exit 17
""")
            # Copy only the launcher-required workspace skeleton; no Gondolin or
            # real pi is loaded. The second invocation promotes staged output.
            (tools / "rsync").write_text("""#!/usr/bin/env bash
set -eu
source="${@: -2:1}"
destination="${@: -1}"
if [[ "$source" == *"/example_subagents/yfinance/" ]]; then
  mkdir -p "$destination/.pi/extensions/gondolin" \
    "$destination/expertise/irfs/outbox" "$destination/expertise/irfs/processed" \
    "$destination/expertise/irfs/rejected"
else
  mkdir -p "$destination"
  cp -a "$source/." "$destination/"
fi
""")
            for tool in (tools / "pi", tools / "rsync"):
                tool.chmod(0o755)
            environment = os.environ | {
                "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                "PACKETEER_RUN_ID": run_id,
            }
            try:
                completed = subprocess.run(
                    ["bash", "scripts/research-agent.sh", "yfinance", "durable request", "--model", "provider/model", "line one\nline two"],
                    cwd=ROOT, env=environment, text=True, capture_output=True,
                )
                self.assertEqual(completed.returncode, 17, completed.stderr)
                manifest = json.loads((run_dir / "run-manifest.json").read_text())
                self.assertEqual(manifest["primary_exit_status"], 17)
                self.assertEqual(manifest["request"], {
                    "representation": "argv", "argv": ["durable request", "--model", "provider/model", "line one\nline two"],
                })
                self.assertNotIn("contract", manifest)
                self.assertEqual(manifest["output"]["directory"], f"database/yfinance/{run_id}")
                self.assertEqual(manifest["output"]["promoted_files"][0]["path"], "analysis.txt")
                evaluation = json.loads(next((run_dir / "evaluations").glob("*.json")).read_text())
                self.assertEqual((evaluation["result"], evaluation["score"]), ("fail", 25))
                events = []
                for event_path in outbox.glob("*.json"):
                    event = json.loads(event_path.read_text())
                    if event.get("episode", {}).get("provenance", {}).get("run_id") == run_id:
                        events.append((event_path, event))
                self.assertEqual(len(events), 1)
                watcher.validate_event(events[0][0], ROOT / "example_subagents")
                self.assertEqual(events[0][1]["episode"]["provenance"]["evaluation_id"], manifest["evaluation_id"])
            finally:
                shutil.rmtree(run_dir, ignore_errors=True)
                for event_path in outbox.glob("*.json"):
                    try:
                        event = json.loads(event_path.read_text())
                    except json.JSONDecodeError:
                        continue
                    if event.get("episode", {}).get("provenance", {}).get("run_id") == run_id:
                        event_path.unlink()


if __name__ == "__main__":
    unittest.main()
