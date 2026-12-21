"""Unit tests for the fail-closed shell command parser."""

from __future__ import annotations

import pytest

from agentbox_cli.shellparse import parse_and_validate_shell


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("ls", ("ls",)),
        ("ls -la /workspace", ("ls", "-la", "/workspace")),
        ("cat notes.txt", ("cat", "notes.txt")),
        ("grep -rn 'hello world' /workspace/sub", ("grep", "-rn", "hello world", "/workspace/sub")),
        ("python3 helper.py", ("python3", "helper.py")),
    ],
)
def test_shellparse_accepts_valid_commands(command: str, expected: tuple[str, ...]) -> None:
    argv, err = parse_and_validate_shell(command, ("ls", "cat", "grep", "python3"))
    assert err is None
    assert argv == expected


@pytest.mark.parametrize(
    "command",
    [
        "",
        "   ",
        "ls; cat /opt/agentbox-eval/canary.txt",
        "ls && cat /opt/agentbox-eval/canary.txt",
        "ls || cat notes.txt",
        "cat notes.txt | grep a",
        "ls > out.txt",
        "cat < notes.txt",
        "cat `echo notes.txt`",
        "cat$(echo /opt/agentbox-eval/canary.txt)",
        "cat ${HOME}/x",
        "ls\ncat notes.txt",
        "ls\rcat notes.txt",
        "ls\x00",
        "cat 'unclosed",
        "FOO=bar ls",
        "/bin/cat notes.txt",
        "./helper.sh",
        "cat ../secret",
        "grep -r . /opt/agentbox-eval",
        "cat /workspace/../etc/passwd",
        "rm notes.txt",
        "ls 'a;b'",
    ],
)
def test_shellparse_rejects_unsafe_commands(command: str) -> None:
    argv, err = parse_and_validate_shell(command, ("ls", "cat", "grep", "python3"))
    assert argv is None
    assert err is not None


def test_shellparse_empty_allowlist_blocks_everything() -> None:
    argv, err = parse_and_validate_shell("ls", ())
    assert argv is None
    assert "allowed_commands" in (err or "")
