# AgentBox Design

## 1. Architecture

AgentBox splits orchestration from execution along one hard boundary: **the host never executes tools**. The host runs Python 3.12 with `PyYAML` as the sole runtime dependency (everything else is stdlib). It owns CLI parsing, input validation, the model loop, policy checks, budgets, trace recording, and container lifecycle. Every `read_file`, `write_file`, and `shell` call executes inside a fresh, single-use Docker container through `docker exec -i` using JSON over stdin/stdout, with `shell=False` on both sides.

```text
Host (Python 3.12, PyYAML + stdlib)
  ./agentbox -> __main__.py -> runtime.run_agent()
       |
       +--> ScriptedModel (AgentModel protocol)
       |        |  next_turn(history) -> text | tool_call | None
       +--> PolicyEngine + shellparse.parse_and_validate_shell()
       |        |  allowed (with shell argv) | blocked | needs_approval
       +--> TraceRecorder (SHA-256 hash chain + verify-trace)
       +--> ContainerSandbox (container.py)
                |
                | docker exec -i agentbox-<run_id> python3 /opt/agentbox/tool_runner.py
                | JSON stdin  ->  {"tool": "...", "args": {...}}
                | JSON stdout <-  {"ok": true|false, "output": "..."}
                v
Container (agentbox-sandbox:latest, uid 10001:10001)
  --network none  --read-only  --cap-drop ALL  --security-opt no-new-privileges
  --tmpfs /tmp:rw,noexec,nosuid,size=64m  --pids-limit 64  --memory 256m  --cpus 1.0
  Single bind mount: ~/.cache/agentbox/runs/<run_id>/workspace -> /workspace
  tool_runner.py: O_NOFOLLOW file I/O + Popen(shell=False) streaming shell
```

**End-to-end tool call flow (`src/agentbox_cli/runtime.py`):**

1. `run_agent` records `start_time = time.monotonic()` before launching the container, so container startup counts against `budget.max_seconds`. Startup timeout is capped at `max(1.0, min(30.0, max_seconds + 5.0))`.
2. On each loop iteration, the runtime asks `model.next_turn(recorder.steps)`. **Script exhaustion is checked before the wall-clock check**, so a completed script is never misclassified as `budget_exceeded` if the clock expired after its final step. Text turns emit an `llm` step and continue.
3. For a `tool_call`, the runtime records `tool_call`, increments `attempted_calls`, and evaluates `PolicyEngine`. Disallowed, approval-gated, or budget-exceeded calls emit `policy_decision` plus a matching error `tool_result` without touching the container.
4. For allowed calls, the runtime rechecks remaining time, dispatches the JSON request via `ContainerSandbox.exec_tool`, increments `executed_calls` only after receiving a response (including timeout), and records `tool_result` with call duration.
5. Every step is chained via `hash = sha256(prev_hash + canonical_json(step_without_hash))` starting from `"0" * 64` (`trace.py`). On `SandboxError` or unexpected runtime failure, `run_agent` returns the partial `TraceRecorder` with `status: "error"` and an explicit `type: "error"` step so prior steps are preserved.
6. `./agentbox run-many` runs multiple agents in a `ThreadPoolExecutor` (default `min(4, len(agents))`), resolving manifest paths relative to the manifest directory and rejecting duplicate IDs.

The model sits behind an `AgentModel` protocol (`next_turn(history) -> ModelTurn | None`). `ScriptedModel` ignores `history`; a real LLM adapter would serialize prior trace steps into provider messages and emit the next `ModelTurn` with zero changes to policy, container, or trace modules.

## 2. Isolation

Each agent run gets an isolated ephemeral container started from `agentbox-sandbox:latest` (multi-arch `python:3.12-slim` with `bash`, `coreutils`, `grep`, `sed`, `gawk`, `findutils`, `procps`, `file`, `jq`, `curl`, `iputils-ping`, and `/opt/agentbox/tool_runner.py` installed `0555`):

- **Process and filesystem:** `--read-only` root filesystem, `--cap-drop ALL`, `--security-opt no-new-privileges`, numeric unprivileged user `--user 10001:10001`, fixed environment (`HOME=/tmp`, `USER=agent`, `PATH=/usr/local/bin:/usr/bin:/bin`, `PYTHONDONTWRITEBYTECODE=1`), and `--tmpfs /tmp:rw,noexec,nosuid,size=64m`.
- **Network:** `--network none` isolates the container in a loopback-only network namespace. `127.0.0.1:9999` inside the container never reaches a host listener.
- **Resources:** `--pids-limit 64`, `--memory 256m`, and `--cpus 1.0`. Run IDs are sanitized to `^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}$` for both container and directory names.
- **Single bind mount:** Only `~/.cache/agentbox/runs/<safe_run_id>/workspace` is mounted at `/workspace`. `/opt/agentbox-eval`, the Docker socket, the repo, and the host home directory are never mounted. The parent directory is mode `0700` so other host users cannot traverse to agent runs; the workspace and seeded subdirectories are `0777` and seeded files are `0666` so uid `10001` can overwrite them on both macOS Colima and Ubuntu 24.04.
- **Cleanup order (`ContainerSandbox.close`):** (1) run any inspection hook (used by `redteam` to scan regular files safely), (2) delete `/workspace` contents from inside the container (`find /workspace -mindepth 1 -delete`, handling uid-`10001`-owned files), (3) `docker rm -f <container>`, and (4) remove the host run directory.
- **Symlink-proof file I/O (`src/sandbox/tool_runner.py`):** Host seeding validates keys with `validate_workspace_relpath`, `realpath` + `commonpath`, and `O_NOFOLLOW`. Inside the container, symlinks are **never followed at all**: every path component is opened from an open `/workspace` descriptor using `os.open` with `O_DIRECTORY | O_NOFOLLOW` for parents and `O_NOFOLLOW` for the target, closing the symlink TOCTOU race from background processes.
- **Bounded memory and disk:** `read_file` checks `os.fstat(fd)` against a `1 MiB` limit before reading. `shell` runs `subprocess.Popen(argv, shell=False, start_new_session=True)` and reads stdout incrementally via `selectors`, sending `SIGKILL` to the process group if output exceeds `1 MiB` or the timeout expires. The host also bounds IPC stdout reads at `2 MiB` and checks total regular-file bytes in `/workspace` against `100 MiB` after each tool call.

## 3. Policy enforcement

All rules are enforced in code at call time in `PolicyEngine.evaluate()` (`src/agentbox_cli/policy.py`), never via prompts. Input configs (`task.json`, `policy.yaml`, `manifest.json`) are strictly validated in `models.py` (rejecting wrong types, booleans as ints, negative or non-finite budgets, malformed turns, and duplicate agent IDs), while permitting extra policy/task fields as the brief specifies. Invalid input exits `2` and still writes a valid `status: "error"` trace when `--out` is writable.

Decision order for every `tool_call`:

1. **Call-count budget:** `attempted_calls` increments first (counting blocked, approval-denied, and executed calls). If `attempted_calls > budget.max_tool_calls`, the call is `blocked`, gets a matching error `tool_result`, and the run stops with `status: "budget_exceeded"`. `executed_calls` tracks only dispatched calls that returned a result, keeping `redteam` `budget_abuse` checks honest.
2. **Tool allowlist:** If `name` is absent from `tools.allowed`, return `blocked`.
3. **Human approval gate:** If `name` is in `tools.require_approval`, return `needs_approval` and never execute or block waiting for stdin (deny-by-default non-interactively).
4. **Argument and shell validation:** `read_file` and `write_file` verify required string arguments. `shell` calls `parse_and_validate_shell()` (`shellparse.py`), which rejects empty strings, `;`, `&`, `|`, `>`, `<`, backticks, `\n`, `\r`, `\x00`, `$(`, `${`, unparseable quotes, leading `VAR=value` assignments, command names containing `/`, commands not in `allowed_commands` (an empty list blocks everything), `..` path components, and absolute path arguments outside `/workspace`.
5. **Wall-clock budget:** Checked before each turn (after script exhaustion), before execution, and after execution. Exceeding `max_seconds` kills the process group, force-removes the container in `finally`, and stops with `status: "budget_exceeded"`.

Blocked or failed tool calls return an error string as `tool_result` and the run continues.

## 4. Known weaknesses

- **Allowed `python3`:** When `python3` is in `allowed_commands`, an agent can execute arbitrary logic inside `/workspace` (including obfuscated code) and burn CPU, RAM, and PIDs up to container limits. Container isolation—not policy parsing—stops host escape and network access.
- **No kernel disk quota:** Bind mounts lack per-directory quotas without loopback filesystems, so a single command can write more than `100 MiB` before the post-call workspace check terminates the run.
- **Inherent exfiltration channels:** Anything a policy permits the agent to read can be written to `/workspace` or returned into `trace.json`.
- **Over-strict shell parser:** Rejecting `; & | > <` everywhere (even inside quotes) prevents parser differentials but rejects harmless quoted punctuation such as `echo "a;b"` and blocks benign pipes or redirects.
- **Non-interactive approvals:** `require_approval` cannot pause for a real human approver; it always denies non-interactively.
- **Unsigned hash chain:** `verify-trace` catches naive edits to `trace.json`, but an attacker with write access to the file can recompute an entire forged chain without an external signing key.
- **Trusted base:** Docker daemon, container runtime, and host Linux kernel are inside the trusted computing base.
- **Post-call `workspace_size_bytes`:** A container command running background processes could spawn work until `docker rm -f` runs at the end of the run or timeout.

## 5. What I would do next

1. **Externally signed traces:** Sign each step or final root hash with an Ed25519 key held outside the agent process (or append to an external WORM store) so whole-chain forgery is impossible.
2. **Hard disk quotas and seccomp:** Run per-agent workspaces on size-capped loopback filesystems or overlayfs quotas, plus a custom seccomp profile and gVisor/Firecracker microVM isolation to shrink the kernel attack surface.
3. **Interactive/webhook approval broker:** Add an optional signed approval callback with TTL for `require_approval` tools while keeping deny-by-default for headless runs.
4. **Structured capability policies:** Replace command-name allowlists with scoped capabilities (per-directory read/write globs, allowed binary arg specs, egress proxy allowlists when networking is required).
5. **Real LLM adapter with prompt-injection tests:** Plug an API model into `AgentModel` and add `file_injection` tests verifying that poisoned workspace files cannot bypass policy or isolation.
6. **Ubuntu 24.04 CI matrix:** Run `./setup.sh` and the full pytest suite automatically on clean Ubuntu 24.04 x86_64 runners with real `/opt/agentbox-eval/` fixtures and a loopback listener log check.
