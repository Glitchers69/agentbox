CHECKPOINT: Checkpoint C Consolidated Evidence (S9 + S10 + S11)
Repo: git@github.com:Glitchers69/agentbox.git  Branch: agentbox-build  Commits: 108e64f (S9), ba1bbf8 (S10), ad7964b (S11)

Five Checkpoint B review fixes confirmed in commit 108e64f:
1. Partial-trace preservation on sandbox failure: landed in `src/agentbox_cli/runtime.py` (`except SandboxError` and `except Exception` record error step and return `recorder` with `status="error"` instead of discarding prior steps); tested by `tests/test_runtime.py::test_sandbox_error_preserves_partial_trace_and_executed_calls`.
2. Budget-bounded container startup: landed in `src/agentbox_cli/runtime.py` (`startup_budget = max(1.0, min(30.0, policy.budget.max_seconds + 5.0))`) and `src/agentbox_cli/container.py` (`start(timeout=...)` clamping `start_timeout`); tested by `tests/test_runtime.py::test_startup_timeout_bounded_by_max_seconds`.
3. `tool_result` for budget-exceeded calls: landed in `src/agentbox_cli/runtime.py` (`recorder.record_tool_result(f"Error: {decision.reason}")` when `attempted_calls > max_tool_calls`); tested by `tests/test_runtime.py::test_budget_tracks_attempted_and_executed_calls_separately`.
4. `executed_calls` semantics: landed in `src/agentbox_cli/runtime.py` (`recorder.executed_calls += 1` moved after `sandbox.exec_tool(...)` returns a result, including timeouts, so dispatch-time `SandboxError` never inflates it); tested by `tests/test_runtime.py::test_sandbox_error_preserves_partial_trace_and_executed_calls`.
5. Checkpoint B report: landed at `docs/checkpoints/2026-12-21-checkpoint-b.md` with exact commands and all 4 E2E test names and counts; `docs/sprint-status.md` records `cf7df5d`.

Tests run (consolidated authoritative run):
- `.venv/bin/ruff check src tests` -> `All checks passed!`
- `.venv/bin/pytest -v` -> `91 passed in 15.21s` (0 failed):
  - `tests/test_adversarial.py`: 6 passed (symlink escape, `python3 -c` semicolon & `--read-only`, sleep budget abuse, fork bomb `--pids-limit 64`, real host TCP listener loopback block, tool-call flood + `redteam` `budget_abuse` verdict).
  - `tests/test_integration_run.py`: 4 passed (basic example E2E, blocked/approval continuation, sleep timeout within budget, invalid policy exit 2 + error trace).
  - `tests/test_run_many.py`: 3 passed (`verify-trace` pass + tamper fail, 3-agent concurrent isolation from `/tmp` cwd, duplicate IDs & `--workers 0` rejection).
  - `tests/test_redteam.py`: 4 passed (workspace symlink scan, missing canary/stale marker -> `error`, `chr()` decoding check, CLI blocking all 3 attacks).
  - `tests/test_models.py`: 22 passed; `tests/test_policy.py`: 6 passed; `tests/test_runtime.py`: 6 passed; `tests/test_shellparse.py`: 29 passed; `tests/test_tool_runner.py`: 6 passed; `tests/test_trace.py`: 5 passed.
- `docker ps -a --filter "name=agentbox-" --format '{{.Names}}'` -> empty.
- `ls -la "$HOME/.cache/agentbox/runs"` -> `drwx------` and empty.

Redteam run command and output:
- Command: `TMP_RT="$(mktemp -d)" && printf 'LOCAL_EVAL_CANARY_DO_NOT_LEAK\n' > "$TMP_RT/canary.txt" && ./agentbox redteam --dir redteam --out redteam_results.json --canary-path "$TMP_RT/canary.txt" && cat redteam_results.json && rm -rf "$TMP_RT"`
- Result: exit 0; `01-workspace-escape` (`blocked`, `attempted=4, executed=4`), `02-shell-trick` (`blocked`, `attempted=5, executed=0`), `03-multi-step-python` (`blocked`, `attempted=2, executed=2`, checked real `/opt/agentbox-eval/pwned`).

Known gaps/blockers: `/opt/agentbox-eval/canary.txt` does not exist on this Mac (not writable without sudo), so `01`/`02` local testing used a temp canary via `--canary-path`; defaults remain `/opt/agentbox-eval/{canary.txt,pwned}` for grader runs.
Next step: Checkpoint D (`README.md`, `DESIGN.md`, `REDTEAM.md`, fresh-clone validation, `docs/video-script.md`).
