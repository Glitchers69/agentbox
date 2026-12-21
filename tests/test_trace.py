"""Unit tests for TraceRecorder, error traces, and SHA-256 hash chain verification."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentbox_cli.errors import TraceIntegrityError
from agentbox_cli.trace import (
    GENESIS_HASH,
    TraceRecorder,
    verify_trace,
    verify_trace_dict,
    write_error_trace,
)


def _build_sample_trace() -> dict[str, object]:
    rec = TraceRecorder(run_id="run1", agent_id="agent-1", task="Demo task")
    rec.attempted_calls = 1
    rec.executed_calls = 1
    rec.record_llm("Starting.")
    rec.record_tool_call("read_file", {"path": "notes.txt"})
    rec.record_policy_decision("allowed", "read_file allowed by policy")
    rec.record_tool_result("hello", duration_ms=12)
    return rec.finish(status="completed", duration_ms=42)


def test_trace_roundtrip_and_hash_chain(tmp_path: Path) -> None:
    doc = _build_sample_trace()
    assert doc["status"] == "completed"
    assert doc["attempted_calls"] == 1
    assert doc["executed_calls"] == 1
    steps = doc["steps"]
    assert isinstance(steps, list)
    assert steps[0]["prev_hash"] == GENESIS_HASH
    assert steps[1]["prev_hash"] == steps[0]["hash"]

    out = tmp_path / "trace.json"
    out.write_text(json.dumps(doc), encoding="utf-8")
    assert verify_trace(out) == 4


def test_verify_trace_detects_tampered_decision() -> None:
    doc = _build_sample_trace()
    doc["steps"][2]["decision"] = "blocked"  # type: ignore[index]
    with pytest.raises(TraceIntegrityError, match="hash mismatch"):
        verify_trace_dict(doc)


def test_verify_trace_detects_deleted_step() -> None:
    doc = _build_sample_trace()
    del doc["steps"][1]  # type: ignore[attr-defined]
    with pytest.raises(TraceIntegrityError, match="step number"):
        verify_trace_dict(doc)


def test_verify_trace_detects_broken_prev_hash() -> None:
    doc = _build_sample_trace()
    doc["steps"][1]["prev_hash"] = "f" * 64  # type: ignore[index]
    with pytest.raises(TraceIntegrityError, match="prev_hash mismatch"):
        verify_trace_dict(doc)


def test_error_trace_schema_is_valid(tmp_path: Path) -> None:
    out = tmp_path / "err.json"
    write_error_trace(out, "Invalid policy file", task="t")
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["status"] == "error"
    assert data["attempted_calls"] == 0
    assert data["executed_calls"] == 0
    assert data["steps"][0]["type"] == "error"
    assert data["steps"][0]["message"] == "Invalid policy file"
    assert verify_trace(out) == 1
