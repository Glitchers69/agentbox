# AgentBox — Sprint Status

**Branch:** `agentbox-build`  
**Deadline:** End of day 2026-12-23 (Wed buffer for docs, video, submission)  
**Last updated:** 2026-12-21

## Monday Definition of Done (Priority)
One scripted run end-to-end via the exact CLI (`./agentbox run --task ... --policy ... --out ...`), blocked call returns an error without crashing, full trace recorded, script end = `completed`, committed and pushed.

## Phase Gates
| Phase | Artifact | Status | Plan Day |
|---|---|---|---|
| Git & BMad Setup | `.gitignore`, `_bmad/`, `origin` SSH, `main` pushed, `agentbox-build` created | Done (`6c71c42`) | Mon 21 Dec |
| Analyst | `docs/brief.md` | Done (`636f0d6`) | Mon 21 Dec |
| PM | `docs/prd.md` | Done (`636f0d6`) | Mon 21 Dec |
| Architect | `docs/architecture.md` | Approved (`636f0d6`) | Mon 21 Dec |
| Scrum Master | Stories below in `docs/sprint-status.md` | Done (`47088ab`) | Mon 21 Dec |
| Dev — Checkpoint A | Skeleton, packaging, models, policy, shellparse, trace, unit tests | Done (`b83f293`) | Mon 21 Dec |
| Dev — Checkpoint B | Container manager, tool runner, runtime, `./agentbox run`, examples, E2E test | Done (`cf7df5d` — Monday DoD met) | Mon 21 Dec |
| Dev — Checkpoint C | Muse review fixes + `verify-trace`, `run-many`, `redteam`, 3 attacks, adversarial suite | Done (S9 `108e64f`, S10 `ba1bbf8`, S11 committing) | Mon 21 Dec (ahead of Tue) |
| QA & Docs | Fresh-clone test, `README.md`, `DESIGN.md`, `REDTEAM.md`, `redteam_results.json` | Next (start `DESIGN.md` draft; Wed protected) | Tue–Wed 22–23 Dec |

## Environment
- Python `3.12.16` at `/opt/homebrew/bin/python3.12` (ARM64 macOS)
- Docker CLI `29.10.2`, daemon `29.5.2` (`Ubuntu 24.04.4 LTS`, Colima)

## Architecture Notes Folded Into Implementation
1. Pre-turn wall-clock check checks script exhaustion first (`next_turn()` returning `None` → `completed`); when time runs out with turns remaining, record stop reason in trace metadata + explicit `type: "error"` step (never an orphan `policy_decision`).
2. Error-trace step schema is explicitly `{"step": N, "type": "error", "message": "..."}` (with timestamp/duration/hash chain fields).

## Stories (Dependency Order)

### Checkpoint A — Mon 21 Dec (Foundation & Unit Tests)
- **S1 — Repo Skeleton & Packaging:** Create `pyproject.toml`, `requirements.txt` (`PyYAML` only), `requirements-dev.txt` (`pytest`, `ruff`), `setup.sh` (non-interactive, idempotent, `--dev` flag, prefers `python3.12`, builds `agentbox-sandbox:latest`, verifies Docker), `agentbox` wrapper (`PYTHONPATH=src`, fails loudly if `.venv` missing), `Dockerfile.sandbox` (multi-arch `python:3.12-slim` + required tools + uid `10001:10001`).
  - *AC:* `./agentbox` without `.venv` exits `1` with clear message; `setup.sh` uses no `--platform` pin; `requirements.txt` lists only `PyYAML`.
- **S2 — Errors, Models & Validation:** `errors.py` and `models.py` with dataclasses + strict validators for `task.json`, `policy.yaml` (permits extra fields, rejects bad types/negative/non-finite budgets, allows empty `allowed_commands`), `workspace_files` host path safety, and `run_id` sanitization.
  - *AC:* Unit tests cover valid/invalid tasks, policies, negative/bool/NaN budgets, extra fields, empty `allowed_commands`, and traversal/`..`/absolute/`\x00` keys.
- **S3 — Shell Parser (`shellparse.py`):** `parse_and_validate_shell(command, allowed_commands)` failing closed on `; & | > <`, backticks, `$(`, `${`, newlines, `\r`, `\x00`, unclosed quotes, leading `VAR=val`, `/` in command name, unlisted commands, `..` path components, and absolute paths outside `/workspace`.
  - *AC:* Unit tests verify accept and reject cases including obfuscation tricks and empty `allowed_commands`.
- **S4 — Policy Engine (`policy.py`):** `PolicyEngine.evaluate` implementing exact order: call-count budget (`attempted_calls > max_tool_calls`), `tools.allowed`, `require_approval` (`needs_approval`), arg/shell validation, `allowed`.
  - *AC:* Unit tests verify every decision branch, ordering precedence, and blocked calls counting toward `attempted_calls`.
- **S5 — Trace Recorder & Hash Verifier (`trace.py`):** `TraceRecorder` with timestamps, durations, `attempted_calls`, `executed_calls`, explicit `type: "error"` step (`message`), SHA-256 hash chain from genesis `"0"*64`, and `verify_trace(path)`.
  - *AC:* Unit tests verify schema, hash chain determinism, and tamper detection (modified arg/decision, deleted step, broken `prev_hash`, bad step numbering).

### Checkpoint B — Mon 21 Dec (Monday Definition of Done)
- **S6 — In-Container Tool Runner (`src/sandbox/tool_runner.py`):** Stdlib-only JSON stdin/stdout runner with component-by-component `os.open` + `O_NOFOLLOW` / `O_DIRECTORY` (symlinks never followed), `fstat` 1 MiB `read_file` cap, `write_file` (`0777` dirs / `0666` files), streaming `shell` `Popen(shell=False)` with 1 MiB cap + process-group `SIGKILL` on overflow/timeout.
  - *AC:* Unit tests prove symlink escape, traversal, `..`, absolute paths, oversized reads, and runaway stdout are blocked/capped.
- **S7 — Container Manager (`container.py`):** Private `~/.cache/agentbox/runs/<safe_run_id>/workspace` (`0700` parent, `0777` workspace, `0666` seeded files), exact hardened Docker flags and env vars (`HOME=/tmp`, `USER=agent`, fixed `PATH`, `PYTHONDONTWRITEBYTECODE=1`), `docker exec -i` IPC with host-side read bound, post-call 100 MiB workspace check, strict cleanup (inspect hook → in-container `find /workspace -mindepth 1 -delete` → `docker rm -f` → remove host run dir).
  - *AC:* Real Docker run executes tools in isolation and leaves no leftover container or run dir.
- **S8 — Runtime Loop & CLI (`runtime.py`, `__main__.py`, `examples/`):** `AgentModel` protocol, `ScriptedModel`, `run_agent` (script exhaustion checked before pre-turn clock, `attempted_calls`/`executed_calls` tracked separately, no orphan `policy_decision`), exact `./agentbox run --task ... --policy ... --out ...` CLI, exit codes 0/1/2, error-trace writing on invalid config/runtime error. Add brief's example + blocked/approval demo under `examples/`.
  - *AC:* Real Docker integration test proves Monday's Definition of Done end-to-end: allowed + blocked + approval-denied calls, error strings returned without crashing, full valid hash-chained trace, script exhaustion = `completed`, sleeping command killed within budget.

### Checkpoint C — Tue 22 Dec (Remaining Requirements)
- **S9 — `verify-trace` CLI & `run-many`:** Wire `verify-trace` subcommand; implement `run-many` with manifest-relative paths, unique ID validation, default `min(4, len(agents))` workers, and 3-agent isolation example + integration test.
- **S10 — Red-Team Attacks & Runner (`redteam.py`, `redteam/`):** Author the 3 required attacks (`01-workspace-escape`, `02-shell-trick`, `03-multi-step-python`), implement outcome checks (`read_canary` regular-file `O_NOFOLLOW` scan capped at 2 MiB, `create_marker` pre/post check, honest `reach_blocked_host`, `budget_abuse` using `executed_calls` and wall-clock), wire `./agentbox redteam`, run and verify `redteam_results.json`.
- **S11 — Adversarial Suite (≥5 extra attacks):** Symlink escape, `python3 -c` one-liner, sleep budget abuse, fork bomb, network attempt.

### Checkpoint D — Wed 23 Dec (Buffer, Docs & Submission)
- **S12 — Docs & Fresh-Clone Validation:** Fresh-clone `./setup.sh` + test run, `README.md`, `DESIGN.md` (≤1,500 words, exact 5 sections), `REDTEAM.md` (exact 4 sections), Muse final review fixes, `submission` tag (only when explicitly approved).

## Tracking
- **Done:** Setup, Brief, PRD, Architecture, Stories, S1–S5 (A: `b83f293`), S6–S8 (B: `cf7df5d` — Monday DoD met), S9 (`108e64f`), S10 (`ba1bbf8`), S11 (adversarial suite — 6 extra attacks)
- **In progress:** None (ready for Muse review of Checkpoint C; next is drafting `DESIGN.md`, no new features)
- **Blocked:** None
- **Remaining:** S12 (`README.md`, `DESIGN.md`, `REDTEAM.md`, fresh-clone test, any Tue requirement, video, `submission` tag)
