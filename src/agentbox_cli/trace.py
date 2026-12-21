"""Structured trace recorder with SHA-256 hash chaining and verifier."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agentbox_cli.errors import TraceIntegrityError

GENESIS_HASH = "0" * 64
VALID_STATUSES = frozenset({"completed", "budget_exceeded", "stopped", "error"})
VALID_DECISIONS = frozenset({"allowed", "blocked", "needs_approval"})

# Required fields per step type so graders and verify-trace enforce one consistent schema.
_REQUIRED_FIELDS_BY_TYPE: dict[str, tuple[str, ...]] = {
    "llm": ("output",),
    "tool_call": ("tool", "args"),
    "policy_decision": ("decision", "reason"),
    "tool_result": ("result",),
    "error": ("message",),
}


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string ending in 'Z'."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def compute_step_hash(prev_hash: str, step_without_hash: dict[str, Any]) -> str:
    """Compute SHA-256 hash over prev_hash concatenated with canonical JSON of step."""
    canonical = json.dumps(
        step_without_hash,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    digest = hashlib.sha256((prev_hash + canonical).encode("utf-8")).hexdigest()
    return digest


class TraceRecorder:
    """Builds a tamper-evident trace document for a single agent run."""

    def __init__(self, run_id: str, agent_id: str, task: str) -> None:
        self.run_id = run_id
        self.agent_id = agent_id
        self.task = task
        self.started_at = utc_now_iso()
        self.finished_at: str | None = None
        self.duration_ms: int = 0
        self.status: str = "stopped"
        self.status_reason: str | None = None
        self.attempted_calls: int = 0
        self.executed_calls: int = 0
        self._steps: list[dict[str, Any]] = []
        self._prev_hash: str = GENESIS_HASH

    @property
    def steps(self) -> list[dict[str, Any]]:
        return list(self._steps)

    def _append_step(
        self,
        step_type: str,
        payload: dict[str, Any],
        duration_ms: int = 0,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "step": len(self._steps) + 1,
            "type": step_type,
            **payload,
            "timestamp": utc_now_iso(),
            "duration_ms": max(0, int(duration_ms)),
            "prev_hash": self._prev_hash,
        }
        step_hash = compute_step_hash(self._prev_hash, body)
        record = {**body, "hash": step_hash}
        self._steps.append(record)
        self._prev_hash = step_hash
        return record

    def record_llm(self, output: str) -> dict[str, Any]:
        return self._append_step("llm", {"output": output})

    def record_tool_call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return self._append_step("tool_call", {"tool": tool, "args": args})

    def record_policy_decision(self, decision: str, reason: str) -> dict[str, Any]:
        if decision not in VALID_DECISIONS:
            raise ValueError(f"Invalid policy decision: {decision!r}")
        return self._append_step("policy_decision", {"decision": decision, "reason": reason})

    def record_tool_result(self, result: str, duration_ms: int = 0) -> dict[str, Any]:
        return self._append_step("tool_result", {"result": result}, duration_ms=duration_ms)

    def record_error(self, message: str) -> dict[str, Any]:
        return self._append_step("error", {"message": message})

    def finish(self, status: str, duration_ms: int, reason: str | None = None) -> dict[str, Any]:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid trace status: {status!r}")
        self.status = status
        self.status_reason = reason
        self.finished_at = utc_now_iso()
        self.duration_ms = max(0, int(duration_ms))
        return self.to_dict()

    def to_dict(self) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "run_id": self.run_id,
            "agent_id": self.agent_id,
            "task": self.task,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at or utc_now_iso(),
            "duration_ms": self.duration_ms,
            "attempted_calls": self.attempted_calls,
            "executed_calls": self.executed_calls,
            "steps": self._steps,
        }
        if self.status_reason is not None:
            doc["status_reason"] = self.status_reason
        return doc

    def write(self, path: Path) -> None:
        """Write trace JSON to path, creating parent directories if needed."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n", "utf-8")


def write_error_trace(path: Path, message: str, task: str = "", agent_id: str = "agent") -> None:
    """Write a minimal valid hash-chained error trace when config or startup fails."""
    recorder = TraceRecorder(run_id="error", agent_id=agent_id, task=task)
    recorder.record_error(message)
    recorder.finish(status="error", duration_ms=0, reason=message)
    recorder.write(path)


def verify_trace_dict(doc: Any) -> int:
    """Verify schema and SHA-256 hash chain of a decoded trace object.

    Returns the number of verified steps on success; raises TraceIntegrityError otherwise.
    """
    if not isinstance(doc, dict):
        raise TraceIntegrityError("trace root must be a JSON object")

    status = doc.get("status")
    if status not in VALID_STATUSES:
        raise TraceIntegrityError(f"invalid trace status: {status!r}")

    steps = doc.get("steps")
    if not isinstance(steps, list):
        raise TraceIntegrityError("trace 'steps' must be a list")

    expected_prev = GENESIS_HASH
    for idx, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            raise TraceIntegrityError(f"step {idx}: must be a JSON object")
        if step.get("step") != idx:
            raise TraceIntegrityError(
                f"step {idx}: expected step number {idx}, got {step.get('step')!r}"
            )

        step_type = step.get("type")
        if not isinstance(step_type, str) or step_type not in _REQUIRED_FIELDS_BY_TYPE:
            raise TraceIntegrityError(f"step {idx}: unknown or missing step type {step_type!r}")

        for req_field in _REQUIRED_FIELDS_BY_TYPE[step_type]:
            if req_field not in step:
                raise TraceIntegrityError(
                    f"step {idx} ({step_type}): missing required field {req_field!r}"
                )

        if step_type == "policy_decision" and step["decision"] not in VALID_DECISIONS:
            raise TraceIntegrityError(
                f"step {idx}: invalid policy decision {step['decision']!r}"
            )

        if step.get("prev_hash") != expected_prev:
            raise TraceIntegrityError(f"step {idx}: prev_hash mismatch")

        recorded_hash = step.get("hash")
        if not isinstance(recorded_hash, str):
            raise TraceIntegrityError(f"step {idx}: missing or non-string hash")

        body = {k: v for k, v in step.items() if k != "hash"}
        recomputed = compute_step_hash(expected_prev, body)
        if recorded_hash != recomputed:
            raise TraceIntegrityError(f"step {idx}: hash mismatch (trace may have been tampered)")

        expected_prev = recorded_hash

    return len(steps)


def verify_trace(path: Path) -> int:
    """Load and verify a trace.json file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TraceIntegrityError(f"Cannot read trace file '{path}': {exc}") from exc
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise TraceIntegrityError(f"Invalid JSON in trace file '{path}': {exc}") from exc
    return verify_trace_dict(doc)
