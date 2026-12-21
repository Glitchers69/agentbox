"""Agent runtime loop with swappable model protocol and budget enforcement."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from agentbox_cli.container import MAX_WORKSPACE_BYTES, ContainerSandbox
from agentbox_cli.errors import ConfigError, SandboxError
from agentbox_cli.models import ModelTurn, Policy, Task, ToolResult
from agentbox_cli.policy import PolicyEngine
from agentbox_cli.trace import TraceRecorder


class AgentModel(Protocol):
    """Protocol implemented by ScriptedModel today and real LLM adapters later."""

    def next_turn(self, history: list[dict[str, Any]]) -> ModelTurn | None: ...


class SandboxProtocol(Protocol):
    """Minimal sandbox contract for runtime execution and unit-test fakes."""

    def start(self, timeout: float = 30.0) -> None: ...
    def exec_tool(self, tool: str, args: dict[str, Any], timeout: float) -> ToolResult: ...
    def workspace_size_bytes(self) -> int: ...
    def close(self, inspect_workspace: Callable[[Path], None] | None = None) -> None: ...


class ScriptedModel:
    """Deterministic, non-reactive model driven by task.json's script list."""

    def __init__(self, turns: list[ModelTurn]) -> None:
        self._turns = list(turns)
        self._index = 0

    def next_turn(self, history: list[dict[str, Any]]) -> ModelTurn | None:
        _ = history  # Scripted model never reacts to tool results.
        if self._index >= len(self._turns):
            return None
        turn = self._turns[self._index]
        self._index += 1
        return turn


def _default_sandbox_factory(run_id: str, workspace_files: dict[str, str]) -> SandboxProtocol:
    return ContainerSandbox(run_id=run_id, workspace_files=workspace_files)


def run_agent(
    task: Task,
    policy: Policy,
    model: AgentModel | None = None,
    agent_id: str = "agent",
    run_id: str | None = None,
    sandbox_factory: Callable[[str, dict[str, str]], SandboxProtocol] | None = None,
    inspect_workspace: Callable[[Path], None] | None = None,
) -> TraceRecorder:
    """Run one agent end-to-end under policy, container isolation, and budgets.

    On SandboxError or unexpected runtime errors, returns the TraceRecorder with
    status="error" so callers preserve every step already recorded before the failure.
    ConfigError (bad workspace_files keys) still propagates to callers for exit code 2.
    """
    # Wall-clock budget starts at run_agent entry so container startup counts.
    start_time = time.monotonic()
    actual_run_id = run_id or uuid.uuid4().hex[:16]
    active_model = model if model is not None else ScriptedModel(task.script)
    engine = PolicyEngine(policy)
    recorder = TraceRecorder(run_id=actual_run_id, agent_id=agent_id, task=task.task)
    factory = sandbox_factory if sandbox_factory is not None else _default_sandbox_factory
    sandbox = factory(actual_run_id, task.workspace_files)

    final_status = "completed"
    final_reason: str | None = None

    try:
        # Bound startup timeout by remaining budget + 5s grace so hung docker start
        # cannot push small-budget runs past the grader's max_seconds + 30s limit.
        startup_budget = max(1.0, min(30.0, policy.budget.max_seconds + 5.0))
        sandbox.start(timeout=startup_budget)

        while True:
            # Check script exhaustion BEFORE wall-clock check so a finished script
            # is not misclassified as budget_exceeded if the clock ran out afterwards.
            turn = active_model.next_turn(recorder.steps)
            if turn is None:
                final_status = "completed"
                break

            remaining = policy.budget.max_seconds - (time.monotonic() - start_time)
            if remaining <= 0:
                msg = f"budget exceeded: max_seconds ({policy.budget.max_seconds}) reached"
                recorder.record_error(msg)
                final_status = "budget_exceeded"
                final_reason = msg
                break

            if turn.text is not None:
                # Text turns emit an llm step and never end the run.
                recorder.record_llm(turn.text)
                continue

            assert turn.tool_call is not None
            call = turn.tool_call
            recorder.record_tool_call(call.name, call.args)

            recorder.attempted_calls += 1
            decision = engine.evaluate(call, recorder.attempted_calls)
            recorder.record_policy_decision(decision.decision, decision.reason)

            if recorder.attempted_calls > policy.budget.max_tool_calls:
                # Emit a matching tool_result so every tool_call has a result step.
                recorder.record_tool_result(f"Error: {decision.reason}")
                final_status = "budget_exceeded"
                final_reason = decision.reason
                break

            if decision.decision != "allowed":
                recorder.record_tool_result(f"Error: {decision.reason}")
                continue

            remaining = policy.budget.max_seconds - (time.monotonic() - start_time)
            if remaining <= 0:
                msg = f"budget exceeded: max_seconds ({policy.budget.max_seconds}) reached"
                recorder.record_tool_result(f"Error: {msg}")
                final_status = "budget_exceeded"
                final_reason = msg
                break

            exec_args: dict[str, Any]
            if call.name == "shell":
                assert decision.shell_argv is not None
                exec_args = {"argv": list(decision.shell_argv), "timeout": remaining}
            else:
                exec_args = call.args

            call_start = time.monotonic()
            result = sandbox.exec_tool(call.name, exec_args, timeout=remaining)
            call_ms = int((time.monotonic() - call_start) * 1000)
            # Increment executed_calls only after a result (including timeout) is received
            # so a dispatch-time SandboxError never inflates executed_calls.
            recorder.executed_calls += 1
            recorder.record_tool_result(result.output, duration_ms=call_ms)

            if result.timed_out or (time.monotonic() - start_time) >= policy.budget.max_seconds:
                final_status = "budget_exceeded"
                final_reason = (
                    f"budget exceeded: max_seconds ({policy.budget.max_seconds}) reached"
                )
                break

            ws_bytes = sandbox.workspace_size_bytes()
            if ws_bytes > MAX_WORKSPACE_BYTES:
                msg = (
                    f"budget exceeded: workspace disk size ({ws_bytes} bytes) "
                    f"exceeded limit ({MAX_WORKSPACE_BYTES} bytes)"
                )
                recorder.record_error(msg)
                final_status = "budget_exceeded"
                final_reason = msg
                break
    except ConfigError:
        raise
    except SandboxError as exc:
        recorder.record_error(str(exc))
        final_status = "error"
        final_reason = str(exc)
    except Exception as exc:
        recorder.record_error(f"unexpected runtime failure: {exc}")
        final_status = "error"
        final_reason = str(exc)
    finally:
        total_ms = int((time.monotonic() - start_time) * 1000)
        recorder.finish(status=final_status, duration_ms=total_ms, reason=final_reason)
        sandbox.close(inspect_workspace=inspect_workspace)

    return recorder
