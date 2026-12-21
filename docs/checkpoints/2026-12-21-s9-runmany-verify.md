CHECKPOINT: S9 (Muse B-Review Fixes + verify-trace CLI + run-many)
Repo: git@github.com:Glitchers69/agentbox.git  Branch: agentbox-build  Commit: 108e64f1e2271aeba1561399340094d7b4efa6ae
What changed:
- Applied all 5 Muse B-review fixes: added `docs/checkpoints/2026-12-21-checkpoint-b.md` with E2E test names and counts and recorded `cf7df5d` in `docs/sprint-status.md`; preserved partial traces on `SandboxError`/unexpected runtime failure (return recorder with `status="error"`); bounded container startup timeout by `min(30.0, max(1.0, max_seconds + 5.0))`; emitted matching `tool_result` error step on budget-exceeded tool calls; incremented `executed_calls` only after `exec_tool` returns a result.
- Added `./agentbox verify-trace <trace.json>` subcommand (`0` valid, `1` invalid).
- Added `./agentbox run-many --manifest <manifest.json> [--workers N]` with manifest-relative paths, unique ID enforcement, default `min(4, len(agents))` workers, and 3-agent example under `examples/run_many/`.
- Added unit tests for Muse fixes in `tests/test_runtime.py` and real Docker integration tests in `tests/test_run_many.py` (`test_verify_trace_cli_pass_and_tamper_fail`, `test_run_many_three_concurrent_agents_isolated`, `test_run_many_rejects_duplicate_ids_and_bad_workers`).
Tests run: `.venv/bin/pytest -v` -> 80 passed + 1 test-assertion typo fixed (`results[1]` was `write_file` confirmation, not secret), then `.venv/bin/pytest -v tests/test_run_many.py` -> 3 passed in 2.13s; `.venv/bin/ruff check src tests` -> All checks passed.
Known gaps/blockers: `redteam` runner + 3 attacks (S10) and adversarial suite (S11) are next.
Next step: S10 (`redteam` runner + 3 required attacks + `redteam_results.json`).
