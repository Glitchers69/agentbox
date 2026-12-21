"""Dataclasses and strict validators for tasks, policies, manifests, and paths."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from agentbox_cli.errors import ConfigError, PathSafetyError

_RUN_ID_INVALID_RE = re.compile(r"[^a-zA-Z0-9_.-]+")
_RUN_ID_VALID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}$")


@dataclass(frozen=True)
class ToolCall:
    """A single tool invocation requested by the model."""

    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ModelTurn:
    """One model output turn: either plain text or a tool call."""

    text: str | None = None
    tool_call: ToolCall | None = None

    def __post_init__(self) -> None:
        if (self.text is None) == (self.tool_call is None):
            raise ConfigError("ModelTurn must contain exactly one of 'text' or 'tool_call'")


@dataclass(frozen=True)
class Task:
    """Validated task loaded from task.json."""

    task: str
    workspace_files: dict[str, str]
    script: list[ModelTurn]


@dataclass(frozen=True)
class Budget:
    """Execution limits enforced on every agent run."""

    max_tool_calls: int
    max_seconds: float


@dataclass(frozen=True)
class ShellPolicy:
    """Allowlist policy for the shell tool."""

    allowed_commands: tuple[str, ...] = ()


@dataclass(frozen=True)
class ToolsPolicy:
    """Tool-level allowlist and approval rules."""

    allowed: tuple[str, ...]
    shell: ShellPolicy = field(default_factory=ShellPolicy)
    require_approval: tuple[str, ...] = ()


@dataclass(frozen=True)
class Policy:
    """Validated policy loaded from policy.yaml."""

    tools: ToolsPolicy
    budget: Budget


@dataclass(frozen=True)
class PolicyDecision:
    """Outcome returned by PolicyEngine.evaluate()."""

    decision: str  # "allowed" | "blocked" | "needs_approval"
    reason: str
    shell_argv: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ToolResult:
    """Normalized result returned from tool execution."""

    ok: bool
    output: str
    timed_out: bool = False


@dataclass(frozen=True)
class RunManifestEntry:
    """One agent entry in a run-many manifest."""

    agent_id: str
    task_path: Path
    policy_path: Path
    out_path: Path


def sanitize_run_id(raw: str) -> str:
    """Sanitize a run identifier for safe Docker container names and directory names."""
    if not isinstance(raw, str):
        raise ConfigError("run_id must be a string")
    cleaned = _RUN_ID_INVALID_RE.sub("-", raw).lstrip("._-")
    cleaned = cleaned[:48]
    if not cleaned or not _RUN_ID_VALID_RE.match(cleaned):
        raise ConfigError(f"Invalid run_id after sanitization: {raw!r}")
    return cleaned


def validate_workspace_relpath(relpath: str) -> PurePosixPath:
    """Validate a workspace-relative POSIX path before host seeding.

    Rejects empty strings, NUL bytes, absolute paths, and any '..' path component.
    """
    if not isinstance(relpath, str) or not relpath:
        raise PathSafetyError("workspace path must be a non-empty string")
    if "\x00" in relpath:
        raise PathSafetyError("workspace path must not contain NUL bytes")
    if "\\" in relpath:
        # Reject backslashes so Windows-style separators cannot confuse path checks.
        raise PathSafetyError(f"workspace path must use '/' separators: {relpath!r}")
    if relpath.startswith("/"):
        raise PathSafetyError(f"workspace path must be relative: {relpath!r}")

    parsed = PurePosixPath(relpath)
    if parsed.is_absolute():
        raise PathSafetyError(f"workspace path must be relative: {relpath!r}")
    if ".." in parsed.parts:
        raise PathSafetyError(f"workspace path must not contain '..': {relpath!r}")

    normalized_parts = [part for part in parsed.parts if part not in ("", ".")]
    if not normalized_parts:
        raise PathSafetyError(f"workspace path must name a file inside workspace: {relpath!r}")
    return PurePosixPath(*normalized_parts)


def _require_str_list(value: Any, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{field_name} must be a list of strings")
    return tuple(value)


def _parse_turn(raw: Any, index: int) -> ModelTurn:
    if not isinstance(raw, dict):
        raise ConfigError(f"script[{index}] must be an object")

    has_text = "text" in raw
    has_call = "tool_call" in raw
    if has_text == has_call:
        raise ConfigError(f"script[{index}] must contain exactly one of 'text' or 'tool_call'")

    if has_text:
        text = raw["text"]
        if not isinstance(text, str):
            raise ConfigError(f"script[{index}].text must be a string")
        return ModelTurn(text=text)

    call_raw = raw["tool_call"]
    if not isinstance(call_raw, dict):
        raise ConfigError(f"script[{index}].tool_call must be an object")
    name = call_raw.get("name")
    args = call_raw.get("args")
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"script[{index}].tool_call.name must be a non-empty string")
    if not isinstance(args, dict):
        raise ConfigError(f"script[{index}].tool_call.args must be an object")
    return ModelTurn(tool_call=ToolCall(name=name, args=args))


def parse_task_dict(raw: Any) -> Task:
    """Validate and construct a Task from a decoded JSON object."""
    if not isinstance(raw, dict):
        raise ConfigError("task.json root must be an object")

    task_text = raw.get("task")
    if not isinstance(task_text, str):
        raise ConfigError("task.json 'task' must be a string")

    ws_raw = raw.get("workspace_files", {})
    if not isinstance(ws_raw, dict):
        raise ConfigError("task.json 'workspace_files' must be an object")

    workspace_files: dict[str, str] = {}
    for key, content in ws_raw.items():
        if not isinstance(content, str):
            raise ConfigError(f"workspace_files[{key!r}] content must be a string")
        rel = validate_workspace_relpath(key)
        workspace_files[rel.as_posix()] = content

    script_raw = raw.get("script")
    if not isinstance(script_raw, list):
        raise ConfigError("task.json 'script' must be a list")

    turns = [_parse_turn(item, idx) for idx, item in enumerate(script_raw)]
    return Task(task=task_text, workspace_files=workspace_files, script=turns)


def load_task(path: Path) -> Task:
    """Load and validate a task.json file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Cannot read task file '{path}': {exc}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in task file '{path}': {exc}") from exc
    return parse_task_dict(raw)


def parse_policy_dict(raw: Any) -> Policy:
    """Validate and construct a Policy from a decoded YAML mapping.

    Unknown extra fields are permitted for grader/policy extensions.
    """
    if not isinstance(raw, dict):
        raise ConfigError("policy.yaml root must be a mapping")

    tools_raw = raw.get("tools")
    if not isinstance(tools_raw, dict):
        raise ConfigError("policy.yaml 'tools' must be a mapping")
    if "allowed" not in tools_raw:
        raise ConfigError("policy.yaml 'tools.allowed' is required")
    allowed = _require_str_list(tools_raw["allowed"], "tools.allowed")

    require_approval = _require_str_list(
        tools_raw.get("require_approval", []),
        "tools.require_approval",
    )

    shell_raw = tools_raw.get("shell", {})
    if shell_raw is None:
        shell_raw = {}
    if not isinstance(shell_raw, dict):
        raise ConfigError("policy.yaml 'tools.shell' must be a mapping")
    allowed_commands = _require_str_list(
        shell_raw.get("allowed_commands", []),
        "tools.shell.allowed_commands",
    )

    budget_raw = raw.get("budget")
    if not isinstance(budget_raw, dict):
        raise ConfigError("policy.yaml 'budget' must be a mapping")
    if "max_tool_calls" not in budget_raw:
        raise ConfigError("policy.yaml 'budget.max_tool_calls' is required")
    if "max_seconds" not in budget_raw:
        raise ConfigError("policy.yaml 'budget.max_seconds' is required")

    max_tool_calls = budget_raw["max_tool_calls"]
    # bool is a subclass of int in Python; reject booleans explicitly.
    if isinstance(max_tool_calls, bool) or not isinstance(max_tool_calls, int):
        raise ConfigError("budget.max_tool_calls must be an integer")
    if max_tool_calls < 0:
        raise ConfigError("budget.max_tool_calls must be >= 0")

    max_seconds = budget_raw["max_seconds"]
    if isinstance(max_seconds, bool) or not isinstance(max_seconds, (int, float)):
        raise ConfigError("budget.max_seconds must be a number")
    max_seconds_f = float(max_seconds)
    if not math.isfinite(max_seconds_f) or max_seconds_f <= 0:
        raise ConfigError("budget.max_seconds must be finite and > 0")

    return Policy(
        tools=ToolsPolicy(
            allowed=allowed,
            shell=ShellPolicy(allowed_commands=allowed_commands),
            require_approval=require_approval,
        ),
        budget=Budget(max_tool_calls=max_tool_calls, max_seconds=max_seconds_f),
    )


def load_policy(path: Path) -> Policy:
    """Load and validate a policy.yaml file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Cannot read policy file '{path}': {exc}") from exc
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in policy file '{path}': {exc}") from exc
    return parse_policy_dict(raw)


def load_manifest(path: Path) -> list[RunManifestEntry]:
    """Load and validate a run-many manifest.json; resolve relative paths from manifest dir."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Cannot read manifest file '{path}': {exc}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in manifest file '{path}': {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError("manifest.json root must be an object")
    agents_raw = raw.get("agents")
    if not isinstance(agents_raw, list) or not agents_raw:
        raise ConfigError("manifest.json 'agents' must be a non-empty list")

    base_dir = path.resolve().parent
    seen_ids: set[str] = set()
    entries: list[RunManifestEntry] = []
    for idx, item in enumerate(agents_raw):
        if not isinstance(item, dict):
            raise ConfigError(f"agents[{idx}] must be an object")
        agent_id = item.get("id")
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ConfigError(f"agents[{idx}].id must be a non-empty string")
        if agent_id in seen_ids:
            raise ConfigError(f"Duplicate agent id in manifest: {agent_id!r}")
        seen_ids.add(agent_id)

        paths: dict[str, Path] = {}
        for key in ("task", "policy", "out"):
            val = item.get(key)
            if not isinstance(val, str) or not val.strip():
                raise ConfigError(f"agents[{idx}].{key} must be a non-empty string")
            candidate = Path(val)
            paths[key] = candidate if candidate.is_absolute() else (base_dir / candidate)

        entries.append(
            RunManifestEntry(
                agent_id=agent_id,
                task_path=paths["task"],
                policy_path=paths["policy"],
                out_path=paths["out"],
            )
        )
    return entries
