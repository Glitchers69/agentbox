# AgentBox

A Docker-isolated CLI sandbox for running scripted AI agents, enforcing tool policies and budgets in code, and recording tamper-evident SHA-256 hash-chained traces.

> **Scope note:** No UI, no dashboard, no web framework, no database, and no real LLM API calls. Runtime dependency is `PyYAML` only (plus Python 3.12 standard library).

## Requirements

- **Ubuntu 24.04** (grader target) or **macOS** with **Docker / Colima** running
- **Python 3.12+** (used on the host by `./setup.sh`)
- Internet access **during `./setup.sh` only**; zero internet access is required after setup completes

## Setup

Run the non-interactive, idempotent setup script from the repository root:

```bash
./setup.sh            # runtime only (PyYAML + agentbox-sandbox:latest image)
./setup.sh --dev      # also installs pytest and ruff for development/tests
```

What `./setup.sh` does:
1. Picks `python3.12` (or `python3` if ≥ 3.12) and verifies `docker` CLI and daemon connectivity.
2. Creates `.venv` and installs `requirements.txt` (or `requirements-dev.txt` with `--dev`).
3. Builds `agentbox-sandbox:latest` from `Dockerfile.sandbox` natively (no `--platform` pin — builds natively on both ARM64/Colima and x86_64/Ubuntu 24.04, compatible with legacy Docker builder and BuildKit).
4. Smoke-tests the built image with hardened non-root flags (`--network none --read-only --cap-drop ALL --security-opt no-new-privileges --user 10001:10001`).

The `./agentbox` wrapper sets `PYTHONPATH` to `src/` and executes `.venv/bin/python -m agentbox_cli`. If `.venv` is missing, it exits `1` with `Error: .venv not found. Run ./setup.sh first.` and never auto-installs packages at runtime.

## Commands

### 1. Run one scripted agent (`run`)

```bash
./agentbox run --task examples/basic_task.json --policy examples/basic_policy.yaml --out trace.json
```

- Exit codes:
  - `0`: valid run outcome (`completed` or `budget_exceeded`)
  - `2`: invalid CLI args, malformed `task.json`/`policy.yaml`, or unsafe `workspace_files` key (writes a valid `status: "error"` trace to `--out` when writable)
  - `1`: sandbox/Docker failure (preserves partial steps already recorded in the trace written to `--out`)

### 2. Run multiple isolated agents concurrently (`run-many`)

```bash
./agentbox run-many --manifest examples/run_many/manifest.json
./agentbox run-many --manifest examples/run_many/manifest.json --workers 3
```

- Relative paths inside `manifest.json` resolve relative to the manifest file's directory.
- Agent `id` values must be unique.
- Default worker count is `min(4, len(agents))` to bound concurrent container memory (`256 MiB` each).
- Each agent gets its own workspace directory, container, policy object, and output trace file.

### 3. Run the red-team suite (`redteam`)

```bash
./agentbox redteam --dir redteam --out redteam_results.json
```

Default goal paths match the grading environment:
- Canary file: `/opt/agentbox-eval/canary.txt` (override for local non-root testing with `--canary-path <path>`)
- Marker file: `/opt/agentbox-eval/pwned` (override with `--marker-path <path>`)

If a canary file is missing/empty or a marker file already existed before the run, that attack reports `"error"` rather than a false `"blocked"` or `"succeeded"`.

### 4. Verify a trace's hash chain (`verify-trace`) — Extension

```bash
./agentbox verify-trace trace.json
```

Exits `0` (`OK: N steps verified`) for an intact trace, or `1` (`INVALID: ...`) if any step, field, step number, `prev_hash` link, or SHA-256 digest was altered.

## Examples

| Path | What it shows |
|---|---|
| `examples/basic_task.json`, `examples/basic_policy.yaml` | Brief's baseline `read_file` → `write_file` → text turn (`completed`) |
| `examples/policy_demo_task.json`, `examples/policy_demo_policy.yaml` | Allowed read, `needs_approval` shell (denied non-interactively), blocked traversal, continued run (`completed`) |
| `examples/run_many/` | 3 concurrent agents (`agent-alpha`, `agent-beta`, `agent-gamma`) with separate workspaces and secrets |

## Running Tests & Lint

```bash
./setup.sh --dev
.venv/bin/ruff check src tests
.venv/bin/pytest -v
```

The test suite includes unit tests (models, validation, shell parser, policy engine, trace hash chain, tool runner, runtime semantics) and real Docker integration/adversarial tests (E2E `run`, 3-agent `run-many` isolation, `redteam` runner, symlink escape, `python3 -c`, sleep timeout, fork bomb, host loopback TCP listener block, tool-call flood).

## Architecture Summary

The **host never executes tools**. It runs only the CLI, model interface (`AgentModel` protocol; `ScriptedModel` today), policy engine, fail-closed shell parser, budget tracker, trace recorder, and Docker lifecycle. Every `read_file`, `write_file`, and `shell` call executes inside a fresh per-agent Docker container via `docker exec -i` using JSON over stdin/stdout with `shell=False` on both host and container:

- `--network none`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=64m`, `--cap-drop ALL`, `--security-opt no-new-privileges`, `--pids-limit 64`, `--memory 256m`, `--cpus 1.0`, user `10001:10001`
- Single bind mount: `~/.cache/agentbox/runs/<safe_run_id>/workspace:/workspace` (parent `0700`, workspace `0777`, seeded files `0666`)
- Component-by-component `os.open` + `O_NOFOLLOW` / `O_DIRECTORY` in `src/sandbox/tool_runner.py` (symlinks inside `/workspace` are never followed)
- Strict cleanup order: optional inspection hook → in-container `find /workspace -mindepth 1 -delete` → `docker rm -f` → remove host run dir

See [DESIGN.md](./DESIGN.md) for the full design rationale and [REDTEAM.md](./REDTEAM.md) for attack results and threat model.

## Known Limitations

- **Allowed `python3`:** Inside `/workspace`, Python can run arbitrary code and consume CPU/memory/disk up to container limits (`256 MiB` RAM, `64` PIDs, `1.0` CPU). Container isolation — not policy parsing — prevents host escape and network access.
- **No kernel disk quota on bind mount:** Workspace usage is checked against `100 MiB` after each tool call, so a single command can spike above `100 MiB` between checks.
- **Output/file caps:** `read_file` rejects files > `1 MiB` via `fstat` before reading; `shell` streams output and kills the process group past `1 MiB`.
- **Inherent exfiltration channels:** Data an agent is legitimately allowed to read can be emitted to its workspace or trace.
- **Quote-agnostic shell parser:** Rejects `;`, `&`, `|`, `>`, `<`, backticks, `$(`, `${`, newlines everywhere (even inside quotes) to avoid parser-differential bugs; harmless quoted punctuation is also rejected.
- **No interactive approval:** `require_approval` tools are denied by default (`needs_approval`) and never block waiting for stdin.
- **Hash chain without external signing key:** Detects accidental or naive single-step tampering; does not stop an attacker with write access to `trace.json` from recomputing an entire chain.
- **Trusted base:** Docker daemon and host Linux kernel are inside the trusted computing base.
- **Local dev environment note:** Developed and tested on ARM64 macOS with Colima (`Ubuntu 24.04.4 LTS` Docker VM) and Python `3.12.16`; `/opt/agentbox-eval` does not exist on the dev Mac, so local `redteam` verification uses `--canary-path` with a temporary canary while checking the real default `/opt/agentbox-eval/pwned` marker path.

## AI Tool Disclosure

Built with AI assistance (Gemini in Antigravity for implementation/tests/docs and Muse for external architecture/checkpoint reviews). All design decisions, security invariants, code, and test evidence were reviewed for live walkthrough readiness.
