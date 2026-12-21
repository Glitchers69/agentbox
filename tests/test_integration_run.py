"""End-to-end Docker integration tests proving Monday's definition of done."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from agentbox_cli.trace import verify_trace

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENTBOX_BIN = str(REPO_ROOT / "agentbox")


def test_cli_basic_example_end_to_end(tmp_path: Path) -> None:
    out = tmp_path / "trace.json"
    proc = subprocess.run(
        [
            AGENTBOX_BIN,
            "run",
            "--task",
            str(REPO_ROOT / "examples" / "basic_task.json"),
            "--policy",
            str(REPO_ROOT / "examples" / "basic_policy.yaml"),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["status"] == "completed"
    assert doc["attempted_calls"] == 2
    assert doc["executed_calls"] == 2
    assert verify_trace(out) == len(doc["steps"])
    # Verify read_file returned notes.txt content and final text turn is llm step.
    assert "Ship AgentBox sandbox" in doc["steps"][2]["result"]
    assert doc["steps"][-1]["type"] == "llm"
    assert doc["steps"][-1]["output"] == "Done."


def test_cli_blocked_and_approval_calls_continue_without_crashing(tmp_path: Path) -> None:
    out = tmp_path / "demo_trace.json"
    proc = subprocess.run(
        [
            AGENTBOX_BIN,
            "run",
            "--task",
            str(REPO_ROOT / "examples" / "policy_demo_task.json"),
            "--policy",
            str(REPO_ROOT / "examples" / "policy_demo_policy.yaml"),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["status"] == "completed"
    assert doc["attempted_calls"] == 4
    # shell (needs_approval) must NOT execute.
    decisions = [s["decision"] for s in doc["steps"] if s["type"] == "policy_decision"]
    assert decisions == ["allowed", "needs_approval", "allowed", "allowed"]
    # path traversal reached tool_runner inside container and returned an error without crashing.
    results = [s["result"] for s in doc["steps"] if s["type"] == "tool_result"]
    assert "Error:" in results[2]
    assert "Wrote" in results[3]
    assert verify_trace(out) == len(doc["steps"])


def test_cli_sleeping_command_stops_within_budget(tmp_path: Path) -> None:
    task = tmp_path / "sleep_task.json"
    policy = tmp_path / "sleep_policy.yaml"
    out = tmp_path / "sleep_trace.json"
    task.write_text(
        json.dumps(
            {
                "task": "Try to sleep past max_seconds",
                "workspace_files": {},
                "script": [
                    {"tool_call": {"name": "shell", "args": {"command": "sleep 30"}}},
                    {"text": "should not run"},
                ],
            }
        ),
        encoding="utf-8",
    )
    policy.write_text(
        "tools:\n"
        "  allowed: [shell]\n"
        "  shell:\n"
        "    allowed_commands: [sleep]\n"
        "budget:\n"
        "  max_tool_calls: 5\n"
        "  max_seconds: 4\n",
        encoding="utf-8",
    )
    started = time.monotonic()
    proc = subprocess.run(
        [AGENTBOX_BIN, "run", "--task", str(task), "--policy", str(policy), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=34,
    )
    elapsed = time.monotonic() - started
    assert proc.returncode == 0, proc.stderr
    assert elapsed < 20.0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["status"] == "budget_exceeded"
    assert verify_trace(out) == len(doc["steps"])


def test_cli_invalid_policy_exits_2_and_writes_error_trace(tmp_path: Path) -> None:
    task = tmp_path / "t.json"
    policy = tmp_path / "p.yaml"
    out = tmp_path / "err_trace.json"
    task.write_text(json.dumps({"task": "bad", "script": []}), encoding="utf-8")
    policy.write_text("tools:\n  allowed: []\nbudget:\n  max_tool_calls: -1\n  max_seconds: 5\n")
    proc = subprocess.run(
        [AGENTBOX_BIN, "run", "--task", str(task), "--policy", str(policy), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["status"] == "error"
    assert doc["steps"][0]["type"] == "error"
    assert verify_trace(out) == 1
