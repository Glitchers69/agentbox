# AgentBox — Sprint Status

**Branch:** `agentbox-build`  
**Deadline:** End of day 2026-12-23 (Wed buffer for docs, video, submission)  
**Last updated:** 2026-12-21

## Monday Definition of Done (Met)
One scripted run end-to-end via the exact CLI (`./agentbox run --task ... --policy ... --out ...`), blocked call returns an error without crashing, full trace recorded, script end = `completed`, committed and pushed (`cf7df5d`).

## Phase Gates
| Phase | Artifact | Status | Plan Day |
|---|---|---|---|
| Git & BMad Setup | `.gitignore`, `_bmad/`, `origin` SSH, `main` pushed, `agentbox-build` created | Done (`6c71c42`) | Mon 21 Dec |
| Analyst | `docs/brief.md` | Done (`636f0d6`) | Mon 21 Dec |
| PM | `docs/prd.md` | Done (`636f0d6`) | Mon 21 Dec |
| Architect | `docs/architecture.md` | Approved (`636f0d6`) | Mon 21 Dec |
| Scrum Master | Stories below in `docs/sprint-status.md` | Done (`47088ab`) | Mon 21 Dec |
| Dev — Checkpoint A | Skeleton, packaging, models, policy, shellparse, trace, unit tests | Done (`b83f293`) | Mon 21 Dec |
| Dev — Checkpoint B | Container manager, tool runner, runtime, `./agentbox run`, examples, E2E test | Done (`cf7df5d`) | Mon 21 Dec |
| Dev — Checkpoint C | Muse B-review fixes + S9 `verify-trace`/`run-many` (`108e64f`), S10 `redteam` + 3 attacks (`ba1bbf8`), S11 adversarial suite (`ad7964b`) | Done (91/91 passed) | Mon 21 Dec |
| QA & Docs — Checkpoint D | `README.md`, `DESIGN.md`, `REDTEAM.md`, fresh-clone test, `docs/video-script.md` | Done (`6b26c8c`, `09ecfc3`, `07744c8`, fresh clone 91/91, video script committing) | Mon 21 Dec (ahead of Wed) |

## Environment
- Python `3.12.16` at `/opt/homebrew/bin/python3.12` (ARM64 macOS)
- Docker CLI `29.10.2`, daemon `29.5.2` (`Ubuntu 24.04.4 LTS`, Colima)

## Architecture Notes Folded Into Implementation
1. Pre-turn wall-clock check checks script exhaustion first (`next_turn()` returning `None` → `completed`); when time runs out with turns remaining, record stop reason in trace metadata + explicit `type: "error"` step (never an orphan `policy_decision`).
2. Error-trace step schema is explicitly `{"step": N, "type": "error", "message": "..."}` (with timestamp/duration/hash chain fields).

## Stories (Dependency Order)
- **S1–S5 (Checkpoint A — Done `b83f293`):** Repo skeleton, `setup.sh --dev`, `agentbox`, `Dockerfile.sandbox`, `.dockerignore`, `errors.py`, `models.py`, `shellparse.py`, `policy.py`, `trace.py`, 62 unit tests.
- **S6–S8 (Checkpoint B — Done `cf7df5d`):** `src/sandbox/tool_runner.py`, `container.py`, `runtime.py`, `./agentbox run` CLI, `examples/`, 76 tests passing (4 real Docker E2E).
- **S9 (Checkpoint C — Done `108e64f`):** All 5 Muse B-review fixes + `verify-trace` CLI + `run-many` + 3-agent example + isolation test.
- **S10 (Checkpoint C — Done `ba1bbf8`):** `redteam.py`, `./agentbox redteam`, 3 required attacks (`01-workspace-escape`, `02-shell-trick`, `03-multi-step-python`), `redteam_results.json`, `tests/test_redteam.py`.
- **S11 (Checkpoint C — Done `ad7964b`):** `tests/test_adversarial.py` (6 extra real Docker attacks). Consolidated suite verified: `91 passed in 15.21s`, `ruff` clean.
- **S12 (Checkpoint D — Done):** `README.md` (`6b26c8c`), `DESIGN.md` (`09ecfc3`, 1,397 words), `REDTEAM.md` (`07744c8`), fresh-clone validation from GitHub (`./setup.sh`, brief example, `verify-trace`, `redteam`, `./setup.sh --dev`, `ruff`, `91 passed in 14.48s`), `docs/video-script.md`.

## Tracking
- **Done:** Setup (`6c71c42`), Brief/PRD/Arch (`636f0d6`), Stories (`47088ab`), Checkpoint A (`b83f293`), Checkpoint B (`cf7df5d`), Checkpoint C (`108e64f`, `ba1bbf8`, `ad7964b`, evidence `38d2eb2`), Checkpoint D (`6b26c8c`, `09ecfc3`, `07744c8`, fresh clone + video script)
- **In progress:** None (awaiting Muse Checkpoint D review and Day-3 additional requirement)
- **Blocked:** None
- **Remaining:** Any Day-3 requirement, live walkthrough readability polish, demo video recording, submission form, merge/tag (`submission` only on explicit approval).
