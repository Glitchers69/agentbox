"""Unit tests for the in-container tool runner (path safety, O_NOFOLLOW, caps)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from sandbox.tool_runner import MAX_OUTPUT_BYTES, MAX_READ_BYTES, dispatch_request


def test_read_and_write_inside_workspace(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    res_w = dispatch_request(
        {"tool": "write_file", "args": {"path": "sub/hello.txt", "content": "hi!"}},
        workspace_root=str(ws),
    )
    assert res_w["ok"] is True
    res_r = dispatch_request(
        {"tool": "read_file", "args": {"path": "sub/hello.txt"}},
        workspace_root=str(ws),
    )
    assert res_r == {"ok": True, "output": "hi!"}


def test_rejects_traversal_and_absolute_paths(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    for bad in ("/etc/passwd", "../secret", "sub/../../secret", "a\x00b", "a\\b"):
        res = dispatch_request({"tool": "read_file", "args": {"path": bad}}, str(ws))
        assert res["ok"] is False


def test_nofollow_blocks_file_and_dir_symlinks(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("TOP_SECRET", encoding="utf-8")
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "x.txt").write_text("DIR_SECRET", encoding="utf-8")

    ws = tmp_path / "ws"
    ws.mkdir()
    os.symlink(outside, ws / "link.txt")
    os.symlink(outside_dir, ws / "dirlink")

    r1 = dispatch_request({"tool": "read_file", "args": {"path": "link.txt"}}, str(ws))
    assert r1["ok"] is False
    assert "symlink" in r1["output"].lower()

    r2 = dispatch_request(
        {"tool": "write_file", "args": {"path": "link.txt", "content": "x"}},
        str(ws),
    )
    assert r2["ok"] is False
    assert outside.read_text(encoding="utf-8") == "TOP_SECRET"

    r3 = dispatch_request({"tool": "read_file", "args": {"path": "dirlink/x.txt"}}, str(ws))
    assert r3["ok"] is False


def test_read_file_enforces_size_cap_before_reading(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    big = ws / "big.txt"
    big.write_bytes(b"a" * (MAX_READ_BYTES + 1))
    res = dispatch_request({"tool": "read_file", "args": {"path": "big.txt"}}, str(ws))
    assert res["ok"] is False
    assert "maximum readable size" in res["output"]


def test_shell_streams_and_caps_output(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    script = f"import sys; sys.stdout.write('A' * {MAX_OUTPUT_BYTES + 50_000})"
    res = dispatch_request(
        {"tool": "shell", "args": {"argv": [sys.executable, "-c", script], "timeout": 10}},
        str(ws),
    )
    assert res["ok"] is True
    assert "[truncated:" in res["output"]


def test_shell_timeout_kills_process(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    res = dispatch_request(
        {
            "tool": "shell",
            "args": {"argv": [sys.executable, "-c", "import time; time.sleep(30)"], "timeout": 0.4},
        },
        str(ws),
    )
    assert res["ok"] is False
    assert res.get("timed_out") is True
