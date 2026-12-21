CHECKPOINT: Checkpoint B (Container Manager, Tool Runner, Runtime, CLI, Monday DoD)
Repo: git@github.com:Glitchers69/agentbox.git  Branch: agentbox-build  Commit: cf7df5d1b7aa6147229e779fc78b5d482377855a
What changed:
- Implemented full stdlib `src/sandbox/tool_runner.py` with component-by-component `os.open` + `O_NOFOLLOW`/`O_DIRECTORY` (symlinks never followed), `fstat` 1 MiB `read_file` cap, `write_file` (`0777` dirs / `0666` files), and streaming `shell` `Popen(shell=False)` with 1 MiB cap + process-group `SIGKILL` on overflow/timeout.
- Implemented `src/agentbox_cli/container.py` (`~/.cache/agentbox/runs/<safe_run_id>/workspace`, `0700` parent, `0777` workspace, `0666` seeded files, exact hardened Docker flags & env vars, bounded IPC reads, 100 MiB workspace check, strict cleanup order ending in in-container delete -> `docker rm -f` -> host rmdir).
- Implemented `src/agentbox_cli/runtime.py` (`AgentModel` protocol, `ScriptedModel`, script-exhaustion-first check, no orphan `policy_decision`, explicit `type: "error"` step, separate `attempted_calls`/`executed_calls`) and `src/agentbox_cli/__main__.py` (`./agentbox run --task ... --policy ... --out ...`, exit codes 0/1/2, error-trace writing).
- Added `examples/{basic,policy_demo}_{task.json,policy.yaml}`, `tests/test_{tool_runner,runtime,integration_run}.py`, `docs/checkpoints/2026-12-21-checkpoint-a.md`, and updated `docs/sprint-status.md` (Monday DoD met).
Tests run:
- `./setup.sh --dev` -> exit 0 (rebuilt `agentbox-sandbox:latest` with real `tool_runner.py`).
- `.venv/bin/ruff check src tests` -> All checks passed.
- `.venv/bin/pytest -v` -> 76 passed, 0 failed in 6.31s.
  - Real Docker E2E tests in `tests/test_integration_run.py` (4 passed): `test_cli_basic_example_end_to_end`, `test_cli_blocked_and_approval_calls_continue_without_crashing`, `test_cli_sleeping_command_stops_within_budget`, `test_cli_invalid_policy_exits_2_and_writes_error_trace`.
- `docker ps -a --filter "name=agentbox-"` -> empty.
- `$HOME/.cache/agentbox/runs` -> `drwx------` and empty.
Known gaps/blockers: `verify-trace` CLI, `run-many`, `redteam` runner + 3 attacks, adversarial suite, and submission docs are Tuesday/Wednesday work (Checkpoint C & D). Also note `setup.sh` runs against Colima's legacy Docker builder (`COPY` + `RUN chmod 0555` instead of `COPY --chmod=0555`).
Next step: Checkpoint C (`verify-trace` CLI, `run-many` + 3-agent isolation test, `redteam` runner + 3 required attacks, ≥5 adversarial tests) — awaiting approval/Muse review of Checkpoints A & B.
