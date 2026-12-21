CHECKPOINT: Checkpoint A (Skeleton, Setup, Models, Policy, Shellparse, Trace, Unit Tests)
Repo: git@github.com:Glitchers69/agentbox.git  Branch: agentbox-build  Commit: b83f293005aebff48d7e7927a7419b84bb496c05
What changed:
- Added packaging and setup: `pyproject.toml`, `requirements.txt` (`PyYAML` only), `requirements-dev.txt`, `.dockerignore`, `Dockerfile.sandbox` (multi-arch `python:3.12-slim`, legacy-builder compatible `COPY` + `RUN chmod 0555`, uid `10001:10001`), `setup.sh` (`--dev`, idempotent, non-interactive), and `agentbox` wrapper (`PYTHONPATH=src`, fails loudly without `.venv`).
- Implemented `errors.py`, `models.py` (strict validation for task/policy/manifest/workspace paths/`run_id`), `shellparse.py` (fail-closed argv parser), `policy.py` (exact decision order), `trace.py` (SHA-256 hash chain, `attempted_calls`/`executed_calls`, explicit `type: "error"` step, `verify_trace`), and placeholder `src/sandbox/tool_runner.py`.
- Added 62 unit tests across `tests/test_{models,policy,shellparse,trace}.py` and updated `docs/sprint-status.md`.
Tests run: `./setup.sh --dev` -> exit 0 (built `agentbox-sandbox:latest` and ran hardened non-root smoke test `Python 3.12.16`); `.venv/bin/pytest -v` -> 62 passed, 0 failed; `.venv/bin/ruff check src tests` -> All checks passed.
Known gaps/blockers: `src/sandbox/tool_runner.py` is currently a placeholder until Checkpoint B; fixed `COPY --chmod=0555` to `COPY` + `RUN chmod 0555` because Colima's legacy Docker builder rejects `--chmod`.
Next step: Checkpoint B (full `tool_runner.py`, `container.py`, `runtime.py`, `./agentbox run` CLI, examples, and real Docker E2E test for Monday's definition of done).
