"""Fail-closed shell command parser and allowlist validator.

This module never invokes a shell or subprocess. It validates the command string
and produces an argv tuple executed directly with shell=False inside the container.
"""

from __future__ import annotations

import re
import shlex
from pathlib import PurePosixPath

# Reject metacharacters everywhere (including inside quotes) to avoid parser differentials
# between Python's shlex and any shell implementation.
_FORBIDDEN_CHARS = (";", "&", "|", ">", "<", "`", "\n", "\r", "\x00")
_FORBIDDEN_SUBSTRINGS = ("$(", "${")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def parse_and_validate_shell(
    command: object,
    allowed_commands: tuple[str, ...] | list[str],
) -> tuple[tuple[str, ...] | None, str | None]:
    """Parse and validate a shell command against allowed_commands.

    Returns (argv_tuple, None) when allowed, or (None, reason) when rejected.
    """
    if not isinstance(command, str) or not command.strip():
        return None, "shell command must be a non-empty string"

    for ch in _FORBIDDEN_CHARS:
        if ch in command:
            return None, f"shell command contains forbidden character {ch!r}"

    for seq in _FORBIDDEN_SUBSTRINGS:
        if seq in command:
            return None, f"shell command contains forbidden expansion {seq!r}"

    try:
        tokens = shlex.split(command, posix=True)
    except ValueError as exc:
        return None, f"shell command could not be parsed safely: {exc}"

    if not tokens:
        return None, "shell command produced no tokens"

    program = tokens[0]
    if _ENV_ASSIGN_RE.match(program):
        return None, "leading environment variable assignments are not allowed"

    # Reject absolute or relative paths such as /bin/cat or ./helper so allowlist
    # entries cannot be bypassed by invoking arbitrary binaries by path.
    if "/" in program:
        return None, f"command name must be a bare name without '/': {program!r}"

    if program not in allowed_commands:
        return None, f"command {program!r} is not in tools.shell.allowed_commands"

    # Defense in depth on top of container isolation: reject parent traversal and
    # absolute paths pointing outside /workspace.
    for arg in tokens[1:]:
        if ".." in PurePosixPath(arg).parts:
            return None, f"shell argument contains forbidden '..' path component: {arg!r}"
        if arg.startswith("/") and arg != "/workspace" and not arg.startswith("/workspace/"):
            return None, f"shell argument references absolute path outside /workspace: {arg!r}"

    return tuple(tokens), None
