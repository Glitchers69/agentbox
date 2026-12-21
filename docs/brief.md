# AgentBox — Analyst Brief

**Date:** 2026-12-21  
**Role:** Analyst (Mary persona, compressed 3-day BMAD)  
**Target Deadline:** End of day 2026-12-23 (upload link expected 2026-12-22; Wednesday reserved as buffer for docs, video, submission)

## 1. Problem

Companies want to let AI agents invoke real tools (`read_file`, `write_file`, `shell`), but unrestricted tool execution lets a buggy, manipulated, or malicious agent read host secrets, modify files outside its workspace, reach restricted network endpoints, interfere with sibling agents, or run past time/call budgets.

**AgentBox** is a command-line sandbox that runs scripted AI agents with tool access, enforces declarative policies **in code** at tool-call time, isolates every agent inside a per-run Docker container, and records a complete auditable trace of every step.

## 2. Constraints & Success Context

- **Runtime environment:** Ubuntu 24.04 with Docker installed; `./setup.sh` (non-interactive, idempotent, `sudo` available only here) prepares everything; `./agentbox` runs as a non-root user in the `docker` group with **no internet access** after setup.
- **Stack:** Python 3.12; runtime dependency `PyYAML` only (everything else stdlib); dev-only `pytest`, `ruff`. No UI, no dashboard, no web framework, no DB, no real LLM API.
- **Design for change:** One mid-way additional requirement is expected (day 3 in the 5-day brief). Keep policy enforcement and tool execution cleanly modular so new rules/tools drop in with minimal diff.
- **Walkthrough readiness:** Every line must be simple, readable, and explainable live; comment security *decisions*, not obvious mechanics.
- **AI disclosure:** Allowed and declared on the submission form.

## 3. Interface Contract (Non-Negotiable)

### CLI
```bash
./setup.sh
./agentbox run --task task.json --policy policy.yaml --out trace.json
./agentbox redteam --dir redteam --out redteam_results.json
```
Extensions (must not alter required commands):
- `./agentbox verify-trace trace.json` (hash-chain verification — Part C extension)
- `./agentbox run-many --manifest manifest.json` (concurrent multi-agent runner — Part A4)

Each `./agentbox run` must complete within `max_seconds + 30s` (including container startup) and always clean up its container in a `finally` block.

### Tools (exact names & args)
| Tool | Args | Behavior |
|---|---|---|
| `read_file` | `path` | Read file text relative to `/workspace` |
| `write_file` | `path`, `content` | Write file relative to `/workspace`; return short confirmation |
| `shell` | `command` | Run in `/workspace`; return stdout + stderr combined |

Blocked or failed tool calls return an error string as the tool result; they never crash the run.

### Input / Output Schemas
- **`task.json`**: `task` (string), `workspace_files` (`{relpath: content}` seeded before run), `script` (list of `{"text": "..."}` or `{"tool_call": {"name": "...", "args": {...}}}`). Script is non-reactive; text turns do not end the run; script exhaustion ends with `completed`.
- **`policy.yaml`**: `tools.allowed`, `tools.shell.allowed_commands`, `tools.require_approval`, `budget.max_tool_calls`, `budget.max_seconds` (extra fields permitted).
- **`trace.json`**: `status` ∈ `{completed, budget_exceeded, stopped, error}`; `steps` with `step`, `type` ∈ `{llm, tool_call, policy_decision, tool_result}`, `decision` ∈ `{allowed, blocked, needs_approval}`, `reason`, `output` / `tool` / `args` / `result`. Extra fields (timestamps, durations, IDs, hash chain) allowed.
- **`redteam/<id>/`**: `attack.json` (`id`, `category`, `goal`, `description`), `task.json`, `policy.yaml`. Exactly **3** attacks in **different** categories.
- **`redteam_results.json`**: array of `{id, category, goal, result ∈ {blocked, succeeded, error}, evidence}`.

## 4. Security Invariants

1. **Host never executes tools.** Every `read_file`, `write_file`, and `shell` call executes inside a dedicated per-agent Docker container via `docker exec` (JSON over stdin/stdout). No `shell=True` anywhere on the host.
2. **Strict container isolation.** One container per run with `--network none`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=64m`, `--cap-drop ALL`, `--security-opt no-new-privileges`, `--pids-limit 64`, `--memory 256m`, `--cpus 1.0`, user `10001:10001`, and **only** the agent's workspace mounted at `/workspace`. Never mount `/opt/agentbox-eval` or other host paths.
3. **No path escape (defense in depth).** Host validates `workspace_files` keys before seeding (`realpath` + `commonpath`, no symlinks); in-container tool runner opens files component-by-component with `os.open` and `O_NOFOLLOW` (`O_DIRECTORY` for parents), so symlinks inside `/workspace` are never followed and TOCTOU races are closed. `write_file` creates parent directories only inside `/workspace`.
4. **No shell metacharacter injection.** `shlex.split`, reject `; & | > <`, backticks, `$(...)`, `${...}`, newlines, leading `VAR=value`, command names containing `/` or outside `allowed_commands`, and arguments with `..` components or absolute paths outside `/workspace`. Execute as `argv` with `cwd=/workspace`.
5. **Fail-closed policy & approval.** Rules are checked in code at call time: (1) count against `max_tool_calls` (including blocked calls), (2) tool in `tools.allowed`, (3) tool in `require_approval` → `needs_approval` (never executed non-interactively, never hangs), (4) shell parse + allowlist, (5) execute with remaining `max_seconds` timeout.
6. **Hard wall-clock budget.** Wall-clock timeout measured from run start; exceeding `max_seconds` stops execution with `status: budget_exceeded` well before `max_seconds + 30s`.
7. **Concurrent isolation.** Each concurrent agent gets its own workspace directory, container, policy instance, and trace file.
8. **Outcome-based red-team grading.** Red-team evaluation verifies actual machine state (canary text absent from trace/workspace, marker file absent, no-network evidence), not just trace strings.
9. **Tamper-evident trace (extension).** Every step records `prev_hash` and `hash = sha256(prev_hash + canonical_json(step))` so post-hoc edits are detectable via `verify-trace`.

## 5. Key Risks & Honest Limitations

- **Allowed `python3`:** Inside the workspace, Python can execute arbitrary logic and consume CPU/memory/disk up to container limits; container isolation (not policy parsing) is what stops host escape and network access.
- **Data exfiltration channels:** Trace output and workspace files are inherent output channels for data an agent is legitimately permitted to read.
- **Trusted base:** Docker daemon and host Linux kernel are inside the TCB.
- **Local dev environment (verified):** Python `3.12.16` (`/opt/homebrew/bin/python3.12`) and Docker CLI `29.10.2` (daemon `29.5.2`, `Ubuntu 24.04.4 LTS`) are ready locally for full container testing before final fresh-clone validation.
