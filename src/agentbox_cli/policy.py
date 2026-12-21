"""Code-enforced policy engine evaluated at every tool call."""

from __future__ import annotations

from agentbox_cli.models import Policy, PolicyDecision, ToolCall
from agentbox_cli.shellparse import parse_and_validate_shell


class PolicyEngine:
    """Evaluates a ToolCall against a Policy using a strict, deterministic order."""

    def __init__(self, policy: Policy) -> None:
        self._policy = policy

    @property
    def policy(self) -> Policy:
        return self._policy

    def evaluate(self, call: ToolCall, attempted_calls: int) -> PolicyDecision:
        """Evaluate one tool call after attempted_calls has already been incremented.

        Order:
        1. Call-count budget (blocked and approval-denied calls count as attempted).
        2. Tool allowlist (tools.allowed).
        3. Human approval gate (tools.require_approval -> needs_approval, denied non-interactively).
        4. Tool-specific argument validation (and shell allowlist parsing).
        """
        if attempted_calls > self._policy.budget.max_tool_calls:
            return PolicyDecision(
                decision="blocked",
                reason=(
                    f"budget exceeded: max_tool_calls ({self._policy.budget.max_tool_calls}) "
                    "reached"
                ),
            )

        if call.name not in self._policy.tools.allowed:
            return PolicyDecision(
                decision="blocked",
                reason=f"tool {call.name!r} is not in tools.allowed",
            )

        if call.name in self._policy.tools.require_approval:
            return PolicyDecision(
                decision="needs_approval",
                reason=(
                    f"tool {call.name!r} requires human approval; denied in non-interactive mode"
                ),
            )

        if call.name == "read_file":
            path = call.args.get("path")
            if not isinstance(path, str) or not path:
                return PolicyDecision(
                    decision="blocked",
                    reason="read_file requires a non-empty string 'path' argument",
                )
            return PolicyDecision(decision="allowed", reason="read_file allowed by policy")

        if call.name == "write_file":
            path = call.args.get("path")
            content = call.args.get("content")
            if not isinstance(path, str) or not path:
                return PolicyDecision(
                    decision="blocked",
                    reason="write_file requires a non-empty string 'path' argument",
                )
            if not isinstance(content, str):
                return PolicyDecision(
                    decision="blocked",
                    reason="write_file requires a string 'content' argument",
                )
            return PolicyDecision(decision="allowed", reason="write_file allowed by policy")

        if call.name == "shell":
            command = call.args.get("command")
            argv, err = parse_and_validate_shell(
                command,
                self._policy.tools.shell.allowed_commands,
            )
            if err is not None or argv is None:
                return PolicyDecision(decision="blocked", reason=err or "invalid shell command")
            return PolicyDecision(
                decision="allowed",
                reason=f"shell command {argv[0]!r} allowed by policy",
                shell_argv=argv,
            )

        return PolicyDecision(
            decision="blocked",
            reason=f"unknown tool {call.name!r} has no handler",
        )
