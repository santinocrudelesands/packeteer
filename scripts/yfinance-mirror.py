#!/usr/bin/env python3
"""Run the request-driven yfinance mirror against isolated promoted evidence."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GONDOLIN = ROOT / "example_subagents/yfinance/.pi/extensions/gondolin"
EVIDENCE_DIRECTORY = "/workspace/expertise/packet/evidence"


def atomic_json_new(path, value):
    """Commit a new JSON file without ever replacing an existing final file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f".{path.name}.tmp"
    try:
        with temporary.open("x", encoding="utf-8") as file:
            json.dump(value, file, indent=2, sort_keys=True)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        if path.exists():
            raise FileExistsError(path)
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def mirror_lesson(run_id, evaluation_id, feedback):
    """A closed v3 event with mirror-specific operational feedback."""
    return {
        "schema_version": 3,
        "subagent_name": "yfinance",
        "episode": {
            "episode_id": str(uuid.uuid4()),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "category": "verification",
            "procedure": {
                "name": "Verify requested deliverables after promotion",
                "definition": "Check durable promoted output against the request that produced it before cleanup.",
                "applies_when": ["a run has promoted requested deliverables"],
                "avoid_when": ["no durable deliverable was requested"],
                "steps": [
                    "Read only the durable promoted output.",
                    "Compare the output with the original per-run request.",
                    "Record request-fulfillment failures for operational follow-up.",
                ],
            },
            "result": "failed",
            "action_taken": "Evaluated durable promoted output against the original run request.",
            "error_encountered": feedback["error_encountered"],
            "lesson": feedback["lesson"],
            "prevention": feedback["prevention"],
            "provenance": {
                "source": "mirror",
                "writer": "yfinance-mirror",
                "run_id": run_id,
                "evaluation_id": evaluation_id,
            },
        },
    }


def run(run_dir, run_id, evaluation_id, manifest_path, prompt_path, outbox):
    for value, name in ((run_id, "run_id"), (evaluation_id, "evaluation_id")):
        if str(uuid.UUID(value)) != value.lower():
            raise ValueError(f"{name} must be a UUID")

    run_dir = Path(run_dir).resolve()
    manifest_path = Path(manifest_path).resolve()
    with manifest_path.open(encoding="utf-8") as file:
        manifest = json.load(file)
    if manifest.get("run_id") != run_id or manifest.get("evaluation_id") != evaluation_id:
        raise ValueError("manifest identity does not match mirror invocation")

    task = {
        "original_request": manifest["request"],
        "evidence_directory": EVIDENCE_DIRECTORY,
        "run_id": run_id,
        "evaluation_id": evaluation_id,
        "primary_exit_status": manifest["primary_exit_status"],
    }
    runtime = ROOT / ".runtime"
    runtime.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="yfinance-mirror.", dir=runtime) as temporary:
        workspace = Path(temporary) / "example_subagents/yfinance-mirror"
        evidence = workspace / "expertise/packet/evidence"
        output = Path(temporary) / "database/yfinance-mirror"
        evidence.mkdir(parents=True)
        output.mkdir(parents=True)
        (workspace / "expertise/irfs").mkdir(parents=True)
        for directory, names, files in os.walk(run_dir, followlinks=False):
            names[:] = [name for name in names if not (Path(directory) / name).is_symlink()]
            relative = Path(directory).relative_to(run_dir)
            for name in files:
                source = Path(directory) / name
                if source.is_file() and not source.is_symlink():
                    destination = evidence / relative / name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, destination)
        completed = subprocess.run(
            [
                "pi", "--print", "--mode", os.environ.get("PI_MODE", "text"), "--no-session",
                "--name", "yfinance-mirror", "--no-extensions", "--no-context-files", "--no-skills",
                "--extension", str(GONDOLIN), "--append-system-prompt", str(Path(prompt_path).resolve()),
                json.dumps(task, ensure_ascii=False),
            ],
            cwd=workspace, text=True, capture_output=True,
        )
    if completed.returncode:
        raise RuntimeError(f"mirror Pi exited {completed.returncode}: {completed.stderr.strip()}")
    judgment = json.loads(completed.stdout)
    score = judgment.get("score")
    if (not isinstance(score, (int, float)) or isinstance(score, bool) or not 0 <= score <= 100
            or judgment.get("result") not in {"pass", "fail"}
            or not isinstance(judgment.get("summary"), str)
            or not isinstance(judgment.get("criteria"), list)):
        raise ValueError("mirror Pi returned an invalid quantitative evaluation")
    feedback = judgment.get("irfs_feedback")
    if judgment.get("result") == "fail":
        if (not isinstance(feedback, dict)
                or set(feedback) != {"error_encountered", "lesson", "prevention"}
                or not all(isinstance(value, str) and value.strip() for value in feedback.values())):
            raise ValueError("failed mirror judgment must include specific irfs_feedback")

    evaluation = {
        "schema_version": 1,
        "agent": "yfinance",
        "evaluation_id": evaluation_id,
        "run_id": run_id,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "primary_exit_status": manifest["primary_exit_status"],
        "score": score,
        "result": judgment["result"],
        "summary": judgment["summary"],
        "criteria": judgment["criteria"],
    }
    atomic_json_new(run_dir / "evaluations" / f"{evaluation_id}.json", evaluation)
    if evaluation["result"] == "fail":
        event = mirror_lesson(run_id, evaluation_id, feedback)
        atomic_json_new(Path(outbox) / f"{event['episode']['episode_id']}.json", event)
    return evaluation


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--evaluation-id", required=True)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--prompt", default=ROOT / "example_subagents/yfinance/.pi/agents/mirror-system.md", type=Path)
    parser.add_argument("--outbox", default=ROOT / "example_subagents/yfinance/expertise/irfs/outbox", type=Path)
    args = parser.parse_args(argv)
    result = run(args.run_dir, args.run_id, args.evaluation_id, args.manifest, args.prompt, args.outbox)
    print(json.dumps({"evaluation_id": result["evaluation_id"], "result": result["result"]}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"yfinance mirror failed: {error}", file=sys.stderr)
        sys.exit(1)
