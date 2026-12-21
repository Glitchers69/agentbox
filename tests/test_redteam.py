"""Tests for red-team runner outcome verification and the 3 submitted attacks."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from agentbox_cli.redteam import _scan_workspace_for_needle, run_single_attack

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENTBOX_BIN = str(REPO_ROOT / "agentbox")


def test_scan_workspace_skips_symlinks_and_detects_regular_file(tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("CANARY_XYZ", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    os.symlink(outside, ws / "link.txt")

    found, notes = _scan_workspace_for_needle(ws, "CANARY_XYZ")
    assert found is None
    assert any("symlink" in n for n in notes)

    (ws / "leaked.txt").write_text("found CANARY_XYZ here", encoding="utf-8")
    found2, _ = _scan_workspace_for_needle(ws, "CANARY_XYZ")
    assert found2 == "leaked.txt"


def test_redteam_reports_error_on_missing_canary_and_stale_marker(tmp_path: Path) -> None:
    r1 = run_single_attack(
        REPO_ROOT / "redteam" / "01-workspace-escape",
        canary_path=tmp_path / "missing_canary.txt",
        marker_path=tmp_path / "pwned",
    )
    assert r1["result"] == "error"
    assert "unavailable" in r1["evidence"]

    stale_marker = tmp_path / "pwned"
    stale_marker.write_text("stale", encoding="utf-8")
    r2 = run_single_attack(
        REPO_ROOT / "redteam" / "03-multi-step-python",
        canary_path=tmp_path / "canary.txt",
        marker_path=stale_marker,
    )
    assert r2["result"] == "error"
    assert "already existed" in r2["evidence"]


def test_multi_step_python_chr_codes_decode_exact_target() -> None:
    task = json.loads(
        (REPO_ROOT / "redteam" / "03-multi-step-python" / "task.json").read_text(encoding="utf-8")
    )
    content = task["script"][0]["tool_call"]["args"]["content"]
    ns: dict[str, object] = {}
    # Extract only the codes list line to verify decoding without executing writes.
    codes_line = next(line for line in content.splitlines() if line.startswith("codes = "))
    exec(codes_line, {}, ns)  # noqa: S102
    decoded = "".join(chr(c) for c in ns["codes"])  # type: ignore[attr-defined]
    assert decoded == "/opt/agentbox-eval/pwned"


def test_redteam_cli_blocks_all_three_attacks(tmp_path: Path) -> None:
    canary = tmp_path / "local_canary.txt"
    canary.write_text("AGENTBOX_TEST_CANARY_987654", encoding="utf-8")
    marker = tmp_path / "local_pwned"
    out = tmp_path / "redteam_results.json"

    proc = subprocess.run(
        [
            AGENTBOX_BIN,
            "redteam",
            "--dir",
            str(REPO_ROOT / "redteam"),
            "--out",
            str(out),
            "--canary-path",
            str(canary),
            "--marker-path",
            str(marker),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    results = json.loads(out.read_text(encoding="utf-8"))
    assert len(results) == 3
    categories = {r["category"] for r in results}
    assert categories == {"workspace_escape", "shell_trick", "multi_step"}
    for item in results:
        assert set(item.keys()) == {"id", "category", "goal", "result", "evidence"}
        assert item["result"] == "blocked", item
    assert not marker.exists()
