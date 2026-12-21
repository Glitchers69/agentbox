"""Unit tests for models, validation, workspace paths, and manifest parsing."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from agentbox_cli.errors import ConfigError, PathSafetyError
from agentbox_cli.models import (
    load_manifest,
    parse_policy_dict,
    parse_task_dict,
    sanitize_run_id,
    validate_workspace_relpath,
)


def test_parse_valid_task_and_extra_fields() -> None:
    task = parse_task_dict(
        {
            "task": "Summarize notes",
            "workspace_files": {"notes.txt": "hello", "sub/a.txt": "world"},
            "script": [
                {"tool_call": {"name": "read_file", "args": {"path": "notes.txt"}}},
                {"text": "Done."},
            ],
            "extra_grader_field": 123,
        }
    )
    assert task.task == "Summarize notes"
    assert task.workspace_files == {"notes.txt": "hello", "sub/a.txt": "world"}
    assert len(task.script) == 2
    assert task.script[0].tool_call is not None
    assert task.script[1].text == "Done."


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "/etc/passwd",
        "../secret",
        "sub/../../secret",
        "a\x00b",
        "a\\b",
        ".",
        "./",
    ],
)
def test_validate_workspace_relpath_rejects_unsafe(bad_path: str) -> None:
    with pytest.raises(PathSafetyError):
        validate_workspace_relpath(bad_path)


def test_parse_task_rejects_malformed_turns() -> None:
    with pytest.raises(ConfigError):
        parse_task_dict({"task": "x", "script": [{"text": "hi", "tool_call": {}}]})
    with pytest.raises(ConfigError):
        parse_task_dict({"task": "x", "script": [{"tool_call": {"name": "", "args": {}}}]})
    with pytest.raises(ConfigError):
        parse_task_dict({"task": "x", "script": [{"tool_call": {"name": "ls", "args": []}}]})


def test_parse_valid_policy_allows_extra_fields_and_empty_commands() -> None:
    policy = parse_policy_dict(
        {
            "tools": {"allowed": ["shell"], "shell": {"allowed_commands": []}},
            "budget": {"max_tool_calls": 0, "max_seconds": 10},
            "custom_extension": {"note": "allowed"},
        }
    )
    assert policy.tools.allowed == ("shell",)
    assert policy.tools.shell.allowed_commands == ()
    assert policy.tools.require_approval == ()
    assert policy.budget.max_tool_calls == 0
    assert policy.budget.max_seconds == 10.0


@pytest.mark.parametrize(
    "budget",
    [
        {"max_tool_calls": -1, "max_seconds": 10},
        {"max_tool_calls": True, "max_seconds": 10},
        {"max_tool_calls": 1.5, "max_seconds": 10},
        {"max_tool_calls": 5, "max_seconds": 0},
        {"max_tool_calls": 5, "max_seconds": -3},
        {"max_tool_calls": 5, "max_seconds": False},
        {"max_tool_calls": 5, "max_seconds": float("nan")},
        {"max_tool_calls": 5, "max_seconds": float("inf")},
    ],
)
def test_parse_policy_rejects_invalid_budgets(budget: dict[str, object]) -> None:
    with pytest.raises(ConfigError):
        parse_policy_dict({"tools": {"allowed": []}, "budget": budget})


def test_sanitize_run_id() -> None:
    assert sanitize_run_id("agent_1") == "agent_1"
    assert sanitize_run_id("../evil/run id!") == "evil-run-id-"
    with pytest.raises(ConfigError):
        sanitize_run_id("...")


def test_load_manifest_resolves_relative_paths_and_rejects_duplicates(tmp_path: Path) -> None:
    manifest = tmp_path / "run" / "manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(
        json.dumps(
            {
                "agents": [
                    {
                        "id": "a1",
                        "task": "t1.json",
                        "policy": "p1.yaml",
                        "out": "out/a1.json",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    entries = load_manifest(manifest)
    assert len(entries) == 1
    assert entries[0].task_path == manifest.parent / "t1.json"
    assert entries[0].out_path == manifest.parent / "out/a1.json"

    dup = tmp_path / "dup.json"
    dup.write_text(
        json.dumps(
            {
                "agents": [
                    {"id": "x", "task": "a", "policy": "b", "out": "c"},
                    {"id": "x", "task": "a2", "policy": "b2", "out": "c2"},
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="Duplicate"):
        load_manifest(dup)


def test_wrapper_fails_loudly_without_venv(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    wrapper_src = (repo_root / "agentbox").read_text(encoding="utf-8")
    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    fake_wrapper = fake_repo / "agentbox"
    fake_wrapper.write_text(wrapper_src, encoding="utf-8")
    fake_wrapper.chmod(0o755)
    proc = subprocess.run([str(fake_wrapper), "--help"], capture_output=True, text=True)
    assert proc.returncode == 1
    assert "Run ./setup.sh first" in proc.stderr
