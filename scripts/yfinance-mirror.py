#!/usr/bin/env python3
"""Run the request-driven yfinance mirror against isolated promoted evidence."""

import argparse
import fcntl
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GONDOLIN = ROOT / "example_subagents/yfinance/adapters/pi/.pi/extensions/gondolin"
MIRROR_TEMPLATE = ROOT / "example_subagents/mirrors/yfinance-mirror"
EVIDENCE_DIRECTORY = "/workspace/expertise/packet/evidence"
DEFAULT_TIMEOUT_SECONDS = 300


def atomic_json_new(path, value):
    """Idempotently publish JSON without a check-then-replace race."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(encoded)
            file.flush()
            os.fsync(file.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != encoded:
                raise
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def mirror_lesson(run_id, evaluation_id, feedback):
    """A deterministic closed v3 event with mirror-specific feedback."""
    episode_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"packeteer:yfinance-mirror:{evaluation_id}"))
    return {
        "schema_version": 3,
        "subagent_name": "yfinance",
        "episode": {
            "episode_id": episode_id,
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
                "source": "mirror", "writer": "yfinance-mirror", "run_id": run_id,
                "evaluation_id": evaluation_id,
            },
        },
    }


def manifest_files(run_dir, manifest):
    output = manifest.get("output")
    records = output.get("promoted_files") if isinstance(output, dict) else None
    if not isinstance(records, list):
        raise ValueError("manifest must bind promoted_files")
    expected, sources = set(), []
    for record in records:
        if (not isinstance(record, dict) or set(record) != {"path", "type", "size_bytes", "sha256"}
                or record["type"] != "file" or not isinstance(record["path"], str)
                or not isinstance(record["size_bytes"], int) or record["size_bytes"] < 0
                or not isinstance(record["sha256"], str) or len(record["sha256"]) != 64):
            raise ValueError("manifest contains invalid promoted file metadata")
        relative = Path(record["path"])
        if relative.is_absolute() or ".." in relative.parts or relative.as_posix() in expected:
            raise ValueError("manifest contains an unsafe or duplicate path")
        source = run_dir / relative
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"promoted evidence is missing or unsafe: {relative}")
        with source.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        if source.stat().st_size != record["size_bytes"] or digest != record["sha256"]:
            raise ValueError(f"promoted evidence does not match manifest: {relative}")
        expected.add(relative.as_posix())
        sources.append((source, relative))
    actual = {
        relative.as_posix() for path in run_dir.rglob("*")
        if path.is_file() and not path.is_symlink()
        and (relative := path.relative_to(run_dir)).as_posix() != "run-manifest.json"
        and relative.parts[0] != "evaluations"
    }
    if actual != expected:
        raise ValueError("promoted evidence file set does not match manifest")
    return sources


def validate_judgment(judgment):
    if not isinstance(judgment, dict):
        raise ValueError("mirror Pi returned a non-object evaluation")
    allowed = {"score", "result", "summary", "criteria", "irfs_feedback"}
    if not set(judgment) <= allowed or not {"score", "result", "summary", "criteria"} <= set(judgment):
        raise ValueError("mirror Pi returned invalid evaluation fields")
    score, result, criteria = judgment["score"], judgment["result"], judgment["criteria"]
    number = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if (not number(score) or not 0 <= score <= 100 or result not in {"pass", "fail"}
            or not isinstance(judgment["summary"], str) or not judgment["summary"].strip()
            or not isinstance(criteria, list) or not criteria):
        raise ValueError("mirror Pi returned an invalid quantitative evaluation")
    total = maximum = 0
    for criterion in criteria:
        if (not isinstance(criterion, dict)
                or set(criterion) != {"criterion", "score", "max_score", "evidence"}
                or not all(isinstance(criterion[key], str) and criterion[key].strip() for key in ("criterion", "evidence"))
                or not number(criterion["score"]) or not number(criterion["max_score"])
                or criterion["max_score"] <= 0 or not 0 <= criterion["score"] <= criterion["max_score"]):
            raise ValueError("mirror Pi returned invalid criteria")
        total += criterion["score"]
        maximum += criterion["max_score"]
    if not math.isclose(total, score) or not math.isclose(maximum, 100):
        raise ValueError("mirror criteria totals do not match score/100")
    if (result == "pass") != (score >= 70):
        raise ValueError("mirror result is inconsistent with score")
    feedback = judgment.get("irfs_feedback")
    if result == "fail" and (not isinstance(feedback, dict)
            or set(feedback) != {"error_encountered", "lesson", "prevention"}
            or not all(isinstance(value, str) and value.strip() for value in feedback.values())):
        raise ValueError("failed mirror judgment must include specific irfs_feedback")
    return judgment


def run(run_dir, run_id, evaluation_id, manifest_path, outbox, timeout=DEFAULT_TIMEOUT_SECONDS):
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("mirror timeout must be a finite number greater than zero")
    evaluation_dir = Path(run_dir).resolve() / "evaluations"
    evaluation_dir.mkdir(parents=True, exist_ok=True)
    with (evaluation_dir / f".{evaluation_id}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _run(run_dir, run_id, evaluation_id, manifest_path, outbox, timeout)


def _run(run_dir, run_id, evaluation_id, manifest_path, outbox, timeout):
    for value, name in ((run_id, "run_id"), (evaluation_id, "evaluation_id")):
        if str(uuid.UUID(value)) != value.lower():
            raise ValueError(f"{name} must be a UUID")
    run_dir, manifest_path = Path(run_dir).resolve(), Path(manifest_path).resolve()
    with manifest_path.open(encoding="utf-8") as file:
        manifest = json.load(file)
    if manifest.get("run_id") != run_id or manifest.get("evaluation_id") != evaluation_id:
        raise ValueError("manifest identity does not match mirror invocation")
    sources = manifest_files(run_dir, manifest)
    evaluation_path = run_dir / "evaluations" / f"{evaluation_id}.json"
    if evaluation_path.exists():
        evaluation = json.loads(evaluation_path.read_text())
        if evaluation.get("run_id") != run_id or evaluation.get("evaluation_id") != evaluation_id:
            raise ValueError("existing evaluation identity mismatch")
        if evaluation["result"] == "fail":
            event = mirror_lesson(run_id, evaluation_id, evaluation["irfs_feedback"])
            event["episode"]["recorded_at"] = evaluation["evaluated_at"]
            atomic_json_new(Path(outbox) / f"{event['episode']['episode_id']}.json", event)
        return evaluation

    task = {"original_request": manifest["request"], "evidence_directory": EVIDENCE_DIRECTORY,
            "run_id": run_id, "evaluation_id": evaluation_id,
            "primary_exit_status": manifest["primary_exit_status"]}
    runtime = ROOT / ".runtime"
    runtime.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="yfinance-mirror.", dir=runtime) as temporary:
        workspace = Path(temporary) / "example_subagents/yfinance-mirror"
        shutil.copytree(MIRROR_TEMPLATE, workspace)
        evidence = workspace / "expertise/packet/evidence"
        (workspace / "expertise/irfs").mkdir(parents=True)
        evidence.mkdir(parents=True)
        # Gondolin resolves /output from this exact runtime workspace layout.
        (Path(temporary) / "database/yfinance-mirror").mkdir(parents=True)
        for source, relative in sources:
            destination = evidence / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        try:
            completed = subprocess.run([
                "pi", "--print", "--mode", os.environ.get("PI_MODE", "text"), "--no-session",
                "--name", "yfinance-mirror", "--no-extensions", "--no-context-files", "--no-skills",
                "--extension", str(GONDOLIN), "--append-system-prompt",
                str(workspace / ".pi/agents/mirror-system.md"), json.dumps(task, ensure_ascii=False),
            ], cwd=workspace, text=True, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"mirror Pi timed out after {timeout:g} seconds") from error
    if completed.returncode:
        raise RuntimeError(f"mirror Pi exited {completed.returncode}: {completed.stderr.strip()}")
    judgment = validate_judgment(json.loads(completed.stdout))
    evaluated_at = datetime.now(timezone.utc).isoformat()
    evaluation = {"schema_version": 1, "agent": "yfinance", "evaluation_id": evaluation_id,
                  "run_id": run_id, "evaluated_at": evaluated_at,
                  "primary_exit_status": manifest["primary_exit_status"],
                  **{key: judgment[key] for key in ("score", "result", "summary", "criteria")}}
    if judgment["result"] == "fail":
        evaluation["irfs_feedback"] = judgment["irfs_feedback"]
    atomic_json_new(evaluation_path, evaluation)
    if evaluation["result"] == "fail":
        event = mirror_lesson(run_id, evaluation_id, judgment["irfs_feedback"])
        event["episode"]["recorded_at"] = evaluated_at
        atomic_json_new(Path(outbox) / f"{event['episode']['episode_id']}.json", event)
    return evaluation


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--evaluation-id", required=True)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--outbox", default=ROOT / "example_subagents/yfinance/workspace/expertise/irfs/outbox", type=Path)
    parser.add_argument("--timeout", type=float,
                        default=float(os.environ.get("YFINANCE_MIRROR_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)),
                        help="maximum mirror Pi runtime in seconds")
    args = parser.parse_args(argv)
    result = run(args.run_dir, args.run_id, args.evaluation_id, args.manifest, args.outbox, args.timeout)
    print(json.dumps({"evaluation_id": result["evaluation_id"], "result": result["result"]}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"yfinance mirror failed: {error}", file=sys.stderr)
        sys.exit(1)
