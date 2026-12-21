"""Unit tests for runtime loop budget semantics and Muse's edge-case notes."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from agentbox_cli.errors import SandboxError
from agentbox_cli.models import (
    Budget,
    ModelTurn,
    Policy,
    ShellPolicy,
    Task,
    ToolCall,
    ToolResult,
    ToolsPolicy,
)
from agentbox_cli.runtime import run_agent
from agentbox_cli.trace import verify_trace_dict


class FakeSandbox:
    def __init__(
        self,
        result: ToolResult | None = None,
        ws_bytes: int = 0,
        raise_on_exec: SandboxError | None = None,
    ) -> None:
        self.started = False
        self.start_timeout: float | None = None
        self.closed = False
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._result = result or ToolResult(ok=True, output="ok")
        self._ws_bytes = ws_bytes
        self._raise_on_exec = raise_on_exec

    def start(self, timeout: float = 30.0) -> None:
        self.started = True
        self.start_timeout = timeout

    def exec_tool(self, tool: str, args: dict[str, Any], timeout: float) -> ToolResult:
        _ = timeout
        if self._raise_on_exec is not None:
            raise self._raise_on_exec
        self.calls.append((tool, args))
        return self._result

    def workspace_size_bytes(self) -> int:
        return self._ws_bytes

    def close(self, inspect_workspace: Callable[[Path], None] | None = None) -> None:
        _ = inspect_workspace
        self.closed = True


def _policy(max_calls: int = 5, max_seconds: float = 30.0) -> Policy:
    return Policy(
        tools=ToolsPolicy(
            allowed=("read_file", "write_file", "shell"),
            shell=ShellPolicy(allowed_commands=("ls",)),
            require_approval=(),
        ),
        budget=Budget(max_tool_calls=max_calls, max_seconds=max_seconds),
    )


def test_budget_tracks_attempted_and_executed_calls_separately() -> None:
    fake = FakeSandbox()
    task = Task(
        task="Budget test",
        workspace_files={},
        script=[
            ModelTurn(tool_call=ToolCall("shell", {"command": "rm x"})),  # blocked (1)
            ModelTurn(tool_call=ToolCall("read_file", {"path": "a.txt"})),  # allowed (2)
            ModelTurn(tool_call=ToolCall("read_file", {"path": "b.txt"})),  # over budget (3)
        ],
    )
    rec = run_agent(task=task, policy=_policy(max_calls=2), sandbox_factory=lambda *_: fake)
    doc = rec.to_dict()
    assert doc["status"] == "budget_exceeded"
    assert doc["attempted_calls"] == 3
    assert doc["executed_calls"] == 1
    assert len(fake.calls) == 1
    assert fake.closed is True
    # Every tool_call must have a matching tool_result (including budget-exceeded call).
    step_types = [s["type"] for s in doc["steps"]]
    assert step_types.count("tool_call") == step_types.count("tool_result") == 3
    assert doc["steps"][-1]["type"] == "tool_result"
    assert "budget exceeded" in doc["steps"][-1]["result"]
    assert verify_trace_dict(doc) > 0


def test_text_turns_do_not_end_run_and_script_exhaustion_completes() -> None:
    fake = FakeSandbox()
    task = Task(
        task="Text turns",
        workspace_files={},
        script=[
            ModelTurn(text="thinking..."),
            ModelTurn(tool_call=ToolCall("read_file", {"path": "a.txt"})),
            ModelTurn(text="still thinking..."),
        ],
    )
    rec = run_agent(task=task, policy=_policy(max_calls=5), sandbox_factory=lambda *_: fake)
    doc = rec.to_dict()
    assert doc["status"] == "completed"
    assert [s["type"] for s in doc["steps"]].count("llm") == 2
    assert verify_trace_dict(doc) == len(doc["steps"])


def test_pre_turn_clock_exhaustion_has_no_orphan_policy_decision() -> None:
    fake = FakeSandbox(result=ToolResult(ok=True, output="ok"))
    task = Task(
        task="Tiny clock",
        workspace_files={},
        script=[ModelTurn(text="first"), ModelTurn(text="second")],
    )
    # 1e-6s expires immediately before turn 1; must emit error step, NOT orphan policy_decision.
    rec = run_agent(task=task, policy=_policy(max_seconds=1e-6), sandbox_factory=lambda *_: fake)
    doc = rec.to_dict()
    assert doc["status"] == "budget_exceeded"
    step_types = [s["type"] for s in doc["steps"]]
    assert "policy_decision" not in step_types
    assert step_types[-1] == "error"
    assert verify_trace_dict(doc) == len(doc["steps"])


def test_workspace_disk_cap_stops_run() -> None:
    fake = FakeSandbox(ws_bytes=101 * 1_048_576)
    task = Task(
        task="Disk cap",
        workspace_files={},
        script=[
            ModelTurn(tool_call=ToolCall("write_file", {"path": "a.bin", "content": "x"})),
            ModelTurn(text="should not run"),
        ],
    )
    rec = run_agent(task=task, policy=_policy(max_calls=5), sandbox_factory=lambda *_: fake)
    doc = rec.to_dict()
    assert doc["status"] == "budget_exceeded"
    assert doc["steps"][-1]["type"] == "error"
    assert "workspace disk size" in doc["steps"][-1]["message"]
    assert verify_trace_dict(doc) == len(doc["steps"])


def test_sandbox_error_preserves_partial_trace_and_executed_calls() -> None:
    fake = FakeSandbox(raise_on_exec=SandboxError("docker exec vanished"))
    task = Task(
        task="Mid-run failure",
        workspace_files={},
        script=[
            ModelTurn(text="before call"),
            ModelTurn(tool_call=ToolCall("read_file", {"path": "a.txt"})),
        ],
    )
    rec = run_agent(task=task, policy=_policy(max_calls=5), sandbox_factory=lambda *_: fake)
    doc = rec.to_dict()
    assert doc["status"] == "error"
    assert doc["attempted_calls"] == 1
    assert doc["executed_calls"] == 0
    step_types = [s["type"] for s in doc["steps"]]
    assert step_types == ["llm", "tool_call", "policy_decision", "error"]
    assert "docker exec vanished" in doc["steps"][-1]["message"]
    assert fake.closed is True
    assert verify_trace_dict(doc) == len(doc["steps"])


def test_startup_timeout_bounded_by_max_seconds() -> None:
    fake = FakeSandbox()
    task = Task(task="Short run", workspace_files={}, script=[])
    run_agent(task=task, policy=_policy(max_seconds=2.0), sandbox_factory=lambda *_: fake)
    assert fake.start_timeout == 7.0
    fake_long = FakeSandbox()
    run_agent(task=task, policy=_policy(max_seconds=120.0), sandbox_factory=lambda *_: fake_long)
    assert fake_long.start_timeout == 30.0
