"""In-container stdlib-only tool runner executed via `docker exec -i`.

Reads one JSON request from stdin and writes one JSON response to stdout.
Security invariants:
- Never follows symlinks inside /workspace (component-by-component os.open + O_NOFOLLOW).
- Never invokes a shell (shell commands run as pre-parsed argv with shell=False).
- Enforces 1 MiB file-read cap via fstat before reading, and 1 MiB streaming shell output cap
  by killing the process group when exceeded.
"""

from __future__ import annotations

import errno
import json
import os
import selectors
import signal
import stat
import subprocess
import sys
import time
from typing import Any

WORKSPACE_ROOT = "/workspace"
MAX_READ_BYTES = 1_048_576
MAX_OUTPUT_BYTES = 1_048_576
READ_CHUNK_BYTES = 8192
TRUNCATION_MARKER = f"\n[truncated: output exceeded {MAX_OUTPUT_BYTES} bytes]"


def _split_safe_relpath(raw_path: object) -> list[str]:
    """Validate and split a workspace-relative POSIX path into safe components."""
    if not isinstance(raw_path, str) or not raw_path:
        raise ValueError("path must be a non-empty string")
    if "\x00" in raw_path:
        raise ValueError("path must not contain NUL bytes")
    if "\\" in raw_path:
        raise ValueError("path must use '/' separators")
    if os.path.isabs(raw_path) or raw_path.startswith("/"):
        raise ValueError("absolute paths are not allowed")

    parts: list[str] = []
    for part in raw_path.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise ValueError("path escapes workspace ('..' is not allowed)")
        parts.append(part)

    if not parts:
        raise ValueError("path must reference a file inside /workspace")
    return parts


def _open_parent_dir_nofollow(
    workspace_fd: int,
    parent_parts: list[str],
    create: bool,
) -> int:
    """Walk parent directories component-by-component using O_DIRECTORY | O_NOFOLLOW."""
    cur_fd = os.dup(workspace_fd)
    try:
        for part in parent_parts:
            if create:
                try:
                    os.mkdir(part, 0o777, dir_fd=cur_fd)
                except FileExistsError:
                    pass
                else:
                    # Ensure umask does not lock out later edits inside the workspace.
                    try:
                        created_fd = os.open(
                            part,
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=cur_fd,
                        )
                    except OSError:
                        raise
                    else:
                        try:
                            os.fchmod(created_fd, 0o777)
                        finally:
                            os.close(created_fd)

            next_fd = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=cur_fd,
            )
            os.close(cur_fd)
            cur_fd = next_fd
        return cur_fd
    except Exception:
        os.close(cur_fd)
        raise


def _handle_read_file(args: dict[str, Any], workspace_root: str = WORKSPACE_ROOT) -> dict[str, Any]:
    parts = _split_safe_relpath(args.get("path"))
    root_fd = os.open(workspace_root, os.O_RDONLY | os.O_DIRECTORY)
    parent_fd = -1
    file_fd = -1
    try:
        parent_fd = _open_parent_dir_nofollow(root_fd, parts[:-1], create=False)
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
        st = os.fstat(file_fd)
        if not stat.S_ISREG(st.st_mode):
            return {"ok": False, "output": "Error: target is not a regular file"}
        if st.st_size > MAX_READ_BYTES:
            return {
                "ok": False,
                "output": f"Error: file exceeds maximum readable size ({MAX_READ_BYTES} bytes)",
            }
        with os.fdopen(file_fd, "r", encoding="utf-8", errors="replace") as handle:
            file_fd = -1  # fd ownership transferred to handle
            content = handle.read(MAX_READ_BYTES + 1)
        if len(content.encode("utf-8", errors="replace")) > MAX_READ_BYTES:
            return {
                "ok": False,
                "output": f"Error: file exceeds maximum readable size ({MAX_READ_BYTES} bytes)",
            }
        return {"ok": True, "output": content}
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return {"ok": False, "output": "Error: symlinks are not allowed inside workspace"}
        return {"ok": False, "output": f"Error: cannot read file: {exc.strerror or exc}"}
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        if parent_fd >= 0:
            os.close(parent_fd)
        os.close(root_fd)


def _handle_write_file(
    args: dict[str, Any],
    workspace_root: str = WORKSPACE_ROOT,
) -> dict[str, Any]:
    parts = _split_safe_relpath(args.get("path"))
    content = args.get("content")
    if not isinstance(content, str):
        return {"ok": False, "output": "Error: content must be a string"}

    encoded = content.encode("utf-8")
    root_fd = os.open(workspace_root, os.O_RDONLY | os.O_DIRECTORY)
    parent_fd = -1
    file_fd = -1
    try:
        parent_fd = _open_parent_dir_nofollow(root_fd, parts[:-1], create=True)
        file_fd = os.open(
            parts[-1],
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
            0o666,
            dir_fd=parent_fd,
        )
        st = os.fstat(file_fd)
        if not stat.S_ISREG(st.st_mode):
            return {"ok": False, "output": "Error: target is not a regular file"}
        try:
            os.fchmod(file_fd, 0o666)
        except OSError:
            pass
        with os.fdopen(file_fd, "wb") as handle:
            file_fd = -1  # fd ownership transferred to handle
            handle.write(encoded)
        return {"ok": True, "output": f"Wrote {len(encoded)} bytes to {'/'.join(parts)}"}
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return {"ok": False, "output": "Error: symlinks are not allowed inside workspace"}
        return {"ok": False, "output": f"Error: cannot write file: {exc.strerror or exc}"}
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        if parent_fd >= 0:
            os.close(parent_fd)
        os.close(root_fd)


def _kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=1)


def _handle_shell(args: dict[str, Any], workspace_root: str = WORKSPACE_ROOT) -> dict[str, Any]:
    argv = args.get("argv")
    timeout = args.get("timeout", 30.0)
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) and x for x in argv):
        return {"ok": False, "output": "Error: shell argv must be a non-empty list of strings"}
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        return {"ok": False, "output": "Error: shell timeout must be positive"}

    deadline = time.monotonic() + float(timeout)
    try:
        # Host validates argv against allowed_commands; container runs with shell=False.
        proc = subprocess.Popen(  # noqa: S603
            argv,
            shell=False,
            cwd=workspace_root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as exc:
        return {"ok": False, "output": f"Error: failed to execute command: {exc.strerror or exc}"}

    assert proc.stdout is not None
    selector = selectors.DefaultSelector()
    chunks: list[bytes] = []
    total_bytes = 0
    truncated = False
    timed_out = False

    try:
        os.set_blocking(proc.stdout.fileno(), False)
        selector.register(proc.stdout, selectors.EVENT_READ)

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                _kill_process_group(proc)
                break

            events = selector.select(timeout=min(remaining, 0.25))
            if not events:
                if proc.poll() is not None:
                    break
                continue

            try:
                data = os.read(proc.stdout.fileno(), READ_CHUNK_BYTES)
            except BlockingIOError:
                continue
            if not data:
                break

            remaining_cap = MAX_OUTPUT_BYTES - total_bytes
            if len(data) > remaining_cap:
                if remaining_cap > 0:
                    chunks.append(data[:remaining_cap])
                    total_bytes += remaining_cap
                truncated = True
                _kill_process_group(proc)
                break

            chunks.append(data)
            total_bytes += len(data)

        if not timed_out and not truncated:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_process_group(proc)
    finally:
        selector.close()
        proc.stdout.close()
        if proc.poll() is None:
            _kill_process_group(proc)

    if timed_out:
        return {
            "ok": False,
            "timed_out": True,
            "output": "Error: shell command timed out",
        }

    text = b"".join(chunks).decode("utf-8", errors="replace")
    if truncated:
        text += TRUNCATION_MARKER
        return {"ok": True, "output": text}

    if proc.returncode != 0:
        if text:
            return {"ok": False, "output": f"{text}\n[exit code: {proc.returncode}]"}
        return {"ok": False, "output": f"Error: command exited with code {proc.returncode}"}

    return {"ok": True, "output": text}


def dispatch_request(req: Any, workspace_root: str = WORKSPACE_ROOT) -> dict[str, Any]:
    """Dispatch a single decoded JSON tool request."""
    if not isinstance(req, dict):
        return {"ok": False, "output": "Error: request must be a JSON object"}
    tool = req.get("tool")
    args = req.get("args")
    if not isinstance(args, dict):
        return {"ok": False, "output": "Error: request args must be a JSON object"}

    try:
        if tool == "read_file":
            return _handle_read_file(args, workspace_root=workspace_root)
        if tool == "write_file":
            return _handle_write_file(args, workspace_root=workspace_root)
        if tool == "shell":
            return _handle_shell(args, workspace_root=workspace_root)
    except ValueError as exc:
        return {"ok": False, "output": f"Error: {exc}"}
    return {"ok": False, "output": f"Error: unknown tool {tool!r}"}


def main() -> int:
    raw = sys.stdin.read()
    try:
        req = json.loads(raw)
    except json.JSONDecodeError as exc:
        response = {"ok": False, "output": f"Error: invalid JSON request: {exc}"}
    else:
        response = dispatch_request(req, workspace_root=WORKSPACE_ROOT)
    sys.stdout.write(json.dumps(response, ensure_ascii=False))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
