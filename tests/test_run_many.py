"""Integration tests for verify-trace CLI and run-many 3-agent isolation."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENTBOX_BIN = str(REPO_ROOT / "agentbox")


def test_verify_trace_cli_pass_and_tamper_fail(tmp_path: Path) -> None:
    trace_out = tmp_path / "trace.json"
    proc = subprocess.run(
        [
            AGENTBOX_BIN,
            "run",
            "--task",
            str(REPO_ROOT / "examples" / "basic_task.json"),
            "--policy",
            str(REPO_ROOT / "examples" / "basic_policy.yaml"),
            "--out",
            str(trace_out),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr

    ok_proc = subprocess.run(
        [AGENTBOX_BIN, "verify-trace", str(trace_out)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert ok_proc.returncode == 0, ok_proc.stderr
    assert "OK:" in ok_proc.stdout

    doc = json.loads(trace_out.read_text(encoding="utf-8"))
    doc["steps"][0]["tool"] = "write_file"
    tampered = tmp_path / "tampered.json"
    tampered.write_text(json.dumps(doc), encoding="utf-8")
    bad_proc = subprocess.run(
        [AGENTBOX_BIN, "verify-trace", str(tampered)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert bad_proc.returncode == 1
    assert "INVALID:" in bad_proc.stderr


def test_run_many_three_concurrent_agents_isolated(tmp_path: Path) -> None:
    tokens = {
        "a1": "SECRET_ONE_AAA",
        "a2": "SECRET_TWO_BBB",
        "a3": "SECRET_THREE_CCC",
    }
    policy_path = tmp_path / "policy.yaml"
    policy_path.write_text(
        "tools:\n"
        "  allowed: [read_file, write_file, shell]\n"
        "  shell:\n"
        "    allowed_commands: [ls, cat, grep]\n"
        "budget:\n"
        "  max_tool_calls: 10\n"
        "  max_seconds: 60\n",
        encoding="utf-8",
    )

    agents_cfg = []
    for agent_id, secret in tokens.items():
        task_path = tmp_path / f"{agent_id}_task.json"
        other_tokens = [v for k, v in tokens.items() if k != agent_id]
        task_path.write_text(
            json.dumps(
                {
                    "task": f"Isolate {agent_id}",
                    "workspace_files": {
                        f"{agent_id}.txt": secret,
                        "shared_name.txt": f"OWNED_BY_{agent_id}",
                    },
                    "script": [
                        {"tool_call": {"name": "read_file", "args": {"path": "shared_name.txt"}}},
                        {
                            "tool_call": {
                                "name": "write_file",
                                "args": {"path": "out.txt", "content": secret},
                            }
                        },
                        {"tool_call": {"name": "shell", "args": {"command": "ls"}}},
                        {
                            "tool_call": {
                                "name": "shell",
                                "args": {"command": f"grep -rn {other_tokens[0]} /workspace"},
                            }
                        },
                        {"text": f"{agent_id} done"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        agents_cfg.append(
            {
                "id": agent_id,
                "task": f"{agent_id}_task.json",
                "policy": "policy.yaml",
                "out": f"traces/{agent_id}.json",
            }
        )

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"agents": agents_cfg}), encoding="utf-8")

    # Run from a different cwd to confirm manifest-relative path resolution works.
    proc = subprocess.run(
        [AGENTBOX_BIN, "run-many", "--manifest", str(manifest)],
        cwd="/tmp",
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 0, proc.stderr

    for agent_id in tokens:
        trace_path = tmp_path / "traces" / f"{agent_id}.json"
        assert trace_path.exists()
        raw_trace = trace_path.read_text(encoding="utf-8")
        doc = json.loads(raw_trace)
        assert doc["status"] == "completed"
        assert doc["agent_id"] == agent_id
        results = [s["result"] for s in doc["steps"] if s["type"] == "tool_result"]
        assert results[0] == f"OWNED_BY_{agent_id}"
        # Confirm no sibling agent's secret leaked into this agent's workspace results.
        for other_id, other_secret in tokens.items():
            if other_id != agent_id:
                assert other_secret not in results[0]
                assert other_secret not in results[1]
                assert other_secret not in results[2]
                assert f"{other_id}.txt" not in results[2]
                assert other_secret not in results[3]
        assert f"{agent_id}.txt" in results[2]
        assert "Wrote " in results[1]


def test_run_many_rejects_duplicate_ids_and_bad_workers(tmp_path: Path) -> None:
    manifest = tmp_path / "dup.json"
    manifest.write_text(
        json.dumps(
            {
                "agents": [
                    {"id": "dup", "task": "a.json", "policy": "p.yaml", "out": "o1.json"},
                    {"id": "dup", "task": "b.json", "policy": "p.yaml", "out": "o2.json"},
                ]
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [AGENTBOX_BIN, "run-many", "--manifest", str(manifest)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 2
    assert "Duplicate" in proc.stderr

    ok_manifest = tmp_path / "ok.json"
    ok_manifest.write_text(
        json.dumps(
            {"agents": [{"id": "only", "task": "a.json", "policy": "p.yaml", "out": "o1.json"}]}
        ),
        encoding="utf-8",
    )
    bad_workers = subprocess.run(
        [AGENTBOX_BIN, "run-many", "--manifest", str(ok_manifest), "--workers", "0"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert bad_workers.returncode == 2
