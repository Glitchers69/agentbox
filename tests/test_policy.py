"""Unit tests for PolicyEngine decision ordering and budget counting."""

from __future__ import annotations

from agentbox_cli.models import Budget, Policy, ShellPolicy, ToolCall, ToolsPolicy
from agentbox_cli.policy import PolicyEngine


def _make_engine(
    allowed: tuple[str, ...] = ("read_file", "write_file", "shell"),
    require_approval: tuple[str, ...] = (),
    allowed_commands: tuple[str, ...] = ("ls", "cat"),
    max_tool_calls: int = 3,
    max_seconds: float = 10.0,
) -> PolicyEngine:
    policy = Policy(
        tools=ToolsPolicy(
            allowed=allowed,
            shell=ShellPolicy(allowed_commands=allowed_commands),
            require_approval=require_approval,
        ),
        budget=Budget(max_tool_calls=max_tool_calls, max_seconds=max_seconds),
    )
    return PolicyEngine(policy)


def test_budget_check_runs_before_everything() -> None:
    engine = _make_engine(allowed=(), max_tool_calls=1)
    # attempted_calls = 2 exceeds max_tool_calls = 1 even for a disallowed tool
    decision = engine.evaluate(ToolCall("shell", {"command": "rm -rf /"}), attempted_calls=2)
    assert decision.decision == "blocked"
    assert "budget exceeded" in decision.reason


def test_disallowed_tool_blocked() -> None:
    engine = _make_engine(allowed=("read_file",))
    decision = engine.evaluate(ToolCall("write_file", {"path": "a", "content": "b"}), 1)
    assert decision.decision == "blocked"
    assert "tools.allowed" in decision.reason


def test_require_approval_returns_needs_approval_before_shell_parse() -> None:
    engine = _make_engine(allowed=("shell",), require_approval=("shell",))
    decision = engine.evaluate(ToolCall("shell", {"command": "ls; whoami"}), 1)
    assert decision.decision == "needs_approval"
    assert "human approval" in decision.reason


def test_allowed_read_write_and_shell() -> None:
    engine = _make_engine()
    assert engine.evaluate(ToolCall("read_file", {"path": "a.txt"}), 1).decision == "allowed"
    assert (
        engine.evaluate(ToolCall("write_file", {"path": "a.txt", "content": "ok"}), 2).decision
        == "allowed"
    )
    shell_dec = engine.evaluate(ToolCall("shell", {"command": "ls -la"}), 3)
    assert shell_dec.decision == "allowed"
    assert shell_dec.shell_argv == ("ls", "-la")


def test_bad_tool_args_blocked() -> None:
    engine = _make_engine()
    assert engine.evaluate(ToolCall("read_file", {"path": ""}), 1).decision == "blocked"
    assert engine.evaluate(ToolCall("write_file", {"path": "a.txt"}), 2).decision == "blocked"
    assert engine.evaluate(ToolCall("shell", {"command": "rm a.txt"}), 3).decision == "blocked"


def test_blocked_calls_count_as_attempted() -> None:
    engine = _make_engine(allowed=("read_file",), max_tool_calls=2)
    d1 = engine.evaluate(ToolCall("shell", {"command": "ls"}), attempted_calls=1)
    d2 = engine.evaluate(ToolCall("read_file", {"path": "ok.txt"}), attempted_calls=2)
    d3 = engine.evaluate(ToolCall("read_file", {"path": "over.txt"}), attempted_calls=3)
    assert d1.decision == "blocked"
    assert d2.decision == "allowed"
    assert d3.decision == "blocked"
    assert "budget exceeded" in d3.reason
