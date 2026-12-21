"""Per-agent Docker container lifecycle and JSON IPC over docker exec."""

from __future__ import annotations

import json
import os
import selectors
import shutil
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agentbox_cli.errors import PathSafetyError, SandboxError
from agentbox_cli.models import ToolResult, sanitize_run_id, validate_workspace_relpath

SANDBOX_IMAGE = "agentbox-sandbox:latest"
MAX_HOST_IPC_BYTES = 2 * 1_048_576
MAX_WORKSPACE_BYTES = 100 * 1_048_576
DEFAULT_RUNS_PARENT = Path.home() / ".cache" / "agentbox" / "runs"


def _ensure_dir_mode(path: Path, mode: int) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, mode)


def _seed_workspace_files(workspace_dir: Path, files: dict[str, str]) -> None:
    """Seed validated workspace_files with 0777 dirs and 0666 files for uid 10001."""
    ws_real = os.path.realpath(workspace_dir)
    for raw_rel, content in files.items():
        rel = validate_workspace_relpath(raw_rel)
        target = workspace_dir / Path(*rel.parts)

        # Reject symlink traversal on any parent or existing target during host seeding.
        probe = workspace_dir
        for part in rel.parts[:-1]:
            probe = probe / part
            if probe.is_symlink():
                raise PathSafetyError(f"workspace seeding refuses symlink parent: {raw_rel!r}")
            probe.mkdir(exist_ok=True)
            # Container uid 10001 must write under this private (0700 parent) run dir.
            os.chmod(probe, 0o777)  # noqa: S103

        if target.is_symlink():
            raise PathSafetyError(f"workspace seeding refuses symlink target: {raw_rel!r}")

        target_real = os.path.realpath(target)
        if os.path.commonpath([ws_real, target_real]) != ws_real or target_real == ws_real:
            raise PathSafetyError(f"workspace seeding path escapes workspace: {raw_rel!r}")

        fd = os.open(
            target,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
            0o666,
        )
        try:
            os.fchmod(fd, 0o666)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                fd = -1
                handle.write(content)
        finally:
            if fd >= 0:
                os.close(fd)


class ContainerSandbox:
    """Manages one hardened ephemeral Docker container and its bind-mounted workspace."""

    def __init__(
        self,
        run_id: str,
        workspace_files: dict[str, str],
        image: str = SANDBOX_IMAGE,
        runs_parent: Path = DEFAULT_RUNS_PARENT,
    ) -> None:
        self.safe_run_id = sanitize_run_id(run_id)
        self.container_name = f"agentbox-{self.safe_run_id}"
        self.image = image
        self.runs_parent = runs_parent
        self.run_dir = runs_parent / self.safe_run_id
        self.workspace_dir = self.run_dir / "workspace"
        self._workspace_files = workspace_files
        self._started = False
        self._closed = False

    def start(self, timeout: float = 30.0) -> None:
        """Create workspace, seed files, and launch hardened detached container."""
        _ensure_dir_mode(self.runs_parent, 0o700)
        _ensure_dir_mode(self.run_dir, 0o700)
        _ensure_dir_mode(self.workspace_dir, 0o777)
        _seed_workspace_files(self.workspace_dir, self._workspace_files)

        start_timeout = max(1.0, min(30.0, float(timeout)))

        cmd = [
            "docker",
            "run",
            "-d",
            "--name",
            self.container_name,
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",  # noqa: S108
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "64",
            "--memory",
            "256m",
            "--cpus",
            "1.0",
            "--user",
            "10001:10001",
            "--env",
            "HOME=/tmp",
            "--env",
            "USER=agent",
            "--env",
            "PATH=/usr/local/bin:/usr/bin:/bin",
            "--env",
            "PYTHONDONTWRITEBYTECODE=1",
            "--workdir",
            "/workspace",
            "--mount",
            f"type=bind,source={self.workspace_dir.resolve()},target=/workspace",
            self.image,
            "sleep",
            "infinity",
        ]
        try:
            proc = subprocess.run(  # noqa: S603
                cmd,
                shell=False,
                capture_output=True,
                text=True,
                timeout=start_timeout,
            )
        except OSError as exc:
            raise SandboxError(f"Failed to invoke docker CLI: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            self._force_remove_container()
            raise SandboxError("Timed out starting sandbox container") from exc

        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            raise SandboxError(f"Failed to start sandbox container: {detail}")
        self._started = True

    def exec_tool(self, tool: str, args: dict[str, Any], timeout: float) -> ToolResult:
        """Send one JSON request to the in-container tool runner with a hard timeout."""
        if not self._started or self._closed:
            raise SandboxError("Sandbox container is not running")

        payload = json.dumps({"tool": tool, "args": args}, ensure_ascii=False).encode("utf-8")
        # Give container runner slightly shorter timeout than host wait so it can kill cleanly.
        exec_timeout = max(0.1, float(timeout))
        deadline = time.monotonic() + exec_timeout + 2.0

        try:
            proc = subprocess.Popen(  # noqa: S603
                [  # noqa: S607
                    "docker",
                    "exec",
                    "-i",
                    self.container_name,
                    "python3",
                    "/opt/agentbox/tool_runner.py",
                ],
                shell=False,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            raise SandboxError(f"Failed to invoke docker exec: {exc}") from exc

        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        try:
            proc.stdin.write(payload)
            proc.stdin.close()
        except BrokenPipeError:
            pass

        selector = selectors.DefaultSelector()
        stdout_chunks: list[bytes] = []
        stderr_chunks: list[bytes] = []
        stdout_len = 0
        stderr_len = 0
        timed_out = False
        overflow = False

        try:
            os.set_blocking(proc.stdout.fileno(), False)
            os.set_blocking(proc.stderr.fileno(), False)
            selector.register(proc.stdout, selectors.EVENT_READ, data="stdout")
            selector.register(proc.stderr, selectors.EVENT_READ, data="stderr")

            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    proc.kill()
                    break

                events = selector.select(timeout=min(remaining, 0.25))
                for key, _ in events:
                    fd = key.fileobj.fileno()
                    try:
                        chunk = os.read(fd, 8192)
                    except BlockingIOError:
                        continue
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    if key.data == "stdout":
                        if stdout_len + len(chunk) > MAX_HOST_IPC_BYTES:
                            overflow = True
                            proc.kill()
                            break
                        stdout_chunks.append(chunk)
                        stdout_len += len(chunk)
                    else:
                        if stderr_len + len(chunk) <= 65536:
                            stderr_chunks.append(chunk)
                            stderr_len += len(chunk)
                if overflow:
                    break

            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1)
        finally:
            selector.close()
            proc.stdout.close()
            proc.stderr.close()

        if timed_out:
            return ToolResult(ok=False, output="Error: tool execution timed out", timed_out=True)
        if overflow:
            return ToolResult(
                ok=False,
                output=f"Error: sandbox response exceeded {MAX_HOST_IPC_BYTES} bytes",
            )

        raw_out = b"".join(stdout_chunks).decode("utf-8", errors="replace").strip()
        raw_err = b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            detail = raw_err or raw_out or f"docker exec exited with code {proc.returncode}"
            return ToolResult(ok=False, output=f"Error: {detail}")

        try:
            decoded = json.loads(raw_out)
        except json.JSONDecodeError:
            return ToolResult(
                ok=False,
                output=f"Error: malformed response from sandbox runner: {raw_out[:200]}",
            )

        if not isinstance(decoded, dict):
            return ToolResult(ok=False, output="Error: invalid sandbox response")

        return ToolResult(
            ok=bool(decoded.get("ok", False)),
            output=str(decoded.get("output", "")),
            timed_out=bool(decoded.get("timed_out", False)),
        )

    def workspace_size_bytes(self) -> int:
        """Compute total size of regular files inside workspace without following symlinks."""
        total = 0
        for root, dirs, files in os.walk(self.workspace_dir, followlinks=False):
            # Do not descend into symlinked directories.
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
            for name in files:
                full = os.path.join(root, name)
                try:
                    st = os.lstat(full)
                except OSError:
                    continue
                if stat.S_ISREG(st.st_mode):
                    total += st.st_size
        return total

    def _clear_workspace_in_container(self) -> None:
        if not self._started:
            return
        try:
            subprocess.run(  # noqa: S603
                [  # noqa: S607
                    "docker",
                    "exec",
                    self.container_name,
                    "find",
                    "/workspace",
                    "-mindepth",
                    "1",
                    "-delete",
                ],
                shell=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(
                f"Warning: failed to clear /workspace inside {self.container_name}: {exc}",
                file=sys.stderr,
            )

    def _force_remove_container(self) -> None:
        try:
            proc = subprocess.run(  # noqa: S603
                ["docker", "rm", "-f", self.container_name],  # noqa: S607
                shell=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(
                f"Warning: failed to remove container {self.container_name}: {exc}",
                file=sys.stderr,
            )
            return

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            if "no such container" not in err.lower():
                print(
                    f"Warning: docker rm -f {self.container_name} returned {err}",
                    file=sys.stderr,
                )

    def close(self, inspect_workspace: Callable[[Path], None] | None = None) -> None:
        """Clean up strictly in order: inspect hook -> in-container delete -> rm -f -> rmdir."""
        if self._closed:
            return
        self._closed = True
        try:
            if inspect_workspace is not None and self.workspace_dir.exists():
                inspect_workspace(self.workspace_dir)
        finally:
            try:
                self._clear_workspace_in_container()
            finally:
                self._force_remove_container()
                if self.run_dir.exists():
                    try:
                        shutil.rmtree(self.run_dir)
                    except OSError as exc:
                        print(
                            f"Warning: failed to remove run dir {self.run_dir}: {exc}",
                            file=sys.stderr,
                        )
