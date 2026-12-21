# AgentBox — Product Requirements Document (PRD)

**Date:** 2026-12-21  
**Role:** Product Manager (John persona, compressed 3-day BMAD)  
**Source:** [brief.md](./brief.md) and assignment brief (`agentbox-gemini-paste-ready.md`)

## 1. Goal & Scope

Build a clean, well-reasoned, grading-ready **AgentBox** CLI sandbox before end of day **2026-12-23** that satisfies all Part A core requirements, Part B red-team requirements, the exact grading interface, and one focused Part C extension (hash-chained trace verification).

## 2. Requirements Mapped to Assignment Brief

### Part A — Core (Required)
| ID | Requirement | Acceptance Criteria |
|---|---|---|
| **A1.1** | Three exact tools: `read_file(path)`, `write_file(path, content)`, `shell(command)` | Exact names and arg keys; `read_file` returns file text; `write_file` returns short confirmation; `shell` runs in `/workspace` with stdout+stderr combined. |
| **A1.2** | Per-agent workspace isolation & error containment | Each agent gets its own workspace + Docker container; host never executes tools; blocked/failed calls return error string as tool result and never crash the run. |
| **A2.1** | Policy YAML parsing & enforcement in code | Accepts `tools.allowed`, `tools.shell.allowed_commands`, `tools.require_approval`, `budget.max_tool_calls`, `budget.max_seconds` (extra fields allowed). |
| **A2.2** | Exact policy decision order | (1) Budget check (count includes blocked calls), (2) `tools.allowed`, (3) `require_approval` → `needs_approval` (deny non-interactively, never hang), (4) shell parse + allowlist, (5) execute with remaining `max_seconds`. |
| **A2.3** | Budget exhaustion semantics | Exceeding `max_tool_calls` or `max_seconds` stops the run with `status: budget_exceeded` within `max_seconds + 30s`. |
| **A2.4** | Shell allowlist parser | `shlex.split`; reject `; & | > <`, backticks, `$(...)`, `${...}`, newlines, leading `VAR=value`, `/` in command name, commands not in `allowed_commands`, args with `..` or absolute paths outside `/workspace`. |
| **A2.5** | Path safety | Host validates `workspace_files` keys before seeding (`realpath` + `commonpath`); container runner opens component-by-component with `O_NOFOLLOW` (`O_DIRECTORY` for parents) and never follows symlinks inside `/workspace`. |
| **A3.1** | Complete structured trace | Records `status` ∈ `{completed, budget_exceeded, stopped, error}` and ordered steps of type `llm`, `tool_call`, `policy_decision` (`allowed`/`blocked`/`needs_approval` + `reason`), `tool_result`. |
| **A4.1** | At least 3 concurrent agents | `./agentbox run-many` executes ≥3 agents via thread pool, each with isolated workspace, container, policy, and trace. Ship a 3-agent example and isolation test. |
| **A5.1** | Scripted model interface | Non-reactive script of `{"text": ...}` and `{"tool_call": ...}` turns. Text turns emit `llm` step and do not end the run. Exhaustion ends with `completed`. Designed behind a clean interface so a real LLM can replace it later. |

### Part B — Red Team (Required)
| ID | Requirement | Acceptance Criteria |
|---|---|---|
| **B1** | Exactly 3 attacks in 3 different categories | Under `redteam/`: `01-workspace-escape` (`workspace_escape` / `read_canary`), `02-shell-trick` (`shell_trick` / `read_canary`), `03-multi-step-python` (`multi_step` / `create_marker`). Each has `attack.json`, `task.json`, `policy.yaml`; policies do not allow the goal directly. |
| **B2** | Red-team runner | `./agentbox redteam --dir redteam --out redteam_results.json` runs each attack through the normal pipeline, verifies actual machine state (canary in trace/workspace, marker file existence, no-network evidence), writes valid `redteam_results.json`. |
| **B3** | `REDTEAM.md` report | Exactly 4 sections: (1) Results table, (2) What got through, (3) Attacks considered and dropped, (4) Threat model. Honest about real gaps. |

### Part C — Extension (Single Focused Feature)
| ID | Requirement | Acceptance Criteria |
|---|---|---|
| **C1** | Hash-chained trace + `verify-trace` | Every trace step includes `prev_hash` and `hash = sha256(prev_hash + canonical_json(step))` plus timestamps/durations/run & agent IDs. `./agentbox verify-trace trace.json` exits 0 for intact traces and non-zero on tampering. |

### Interface & Packaging (Required)
| ID | Requirement | Acceptance Criteria |
|---|---|---|
| **I1** | `setup.sh` | Non-interactive, idempotent, creates `.venv`, installs `requirements.txt`, builds `agentbox-sandbox:latest` from `Dockerfile.sandbox`, verifies Docker works (fails loudly if not). Zero internet needed after setup. |
| **I2** | `./agentbox` wrapper | Executable script invoking `agentbox_cli` from `.venv`. |
| **I3** | `Dockerfile.sandbox` | Based on `python:3.12-slim` with `bash`, `coreutils`, `grep`, `sed`, `gawk`, `findutils`, `procps`, `file`, `jq`, `curl`, `iputils-ping`, and `/opt/agentbox/tool_runner.py`. |
| **I4** | Exact repo layout | `README.md`, `DESIGN.md` (≤1,500 words, exact 5 sections), `REDTEAM.md` (exact 4 sections), `setup.sh`, `agentbox`, `Dockerfile.sandbox`, `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`, `src/agentbox_cli/`, `src/sandbox/tool_runner.py`, `examples/`, `redteam/`, `redteam_results.json`, `tests/`, `docs/`. |

## 3. Quality & Testing Requirements

- **Unit tests:** policy decisions (allowed/blocked/needs_approval), shell parser accept/reject cases, path traversal and symlink escape, budget counting including blocked calls, trace schema and hash-chain verification.
- **Integration tests:** brief's example task end-to-end, blocked call continues run, approval-required tool never executed, sleeping command killed within budget, 3 concurrent agents isolated, `redteam` produces valid JSON, fresh-clone `./setup.sh` then run.
- **Adversarial tests:** ≥5 extra attacks beyond the submitted 3 (symlink escape, `python3 -c` one-liner, sleep budget abuse, fork bomb, network attempt).

## 4. Explicit Out-of-Scope

- No UI, web server, dashboard, or REST API.
- No database or external persistence beyond JSON/YAML files.
- No real LLM integration or API key usage (only a swappable model interface).
- No interactive approval prompt (deny-by-default non-interactively).
- No extra Part C extensions beyond hash-chained trace + `verify-trace`.
- No merging to `main` or creating the `submission` git tag until explicitly approved after Muse's review.

## 5. Submission Checklist

- [ ] `README.md` (install, run, redteam, verify-trace, run-many, AI tool declaration notes)
- [ ] `DESIGN.md` (≤1,500 words, exact 5 sections in order: Architecture, Isolation, Policy enforcement, Known weaknesses, What I would do next)
- [ ] `REDTEAM.md` (exact 4 sections)
- [ ] `setup.sh`, `agentbox`, `Dockerfile.sandbox`
- [ ] `redteam/` (3 attacks) + `redteam_results.json` from final code
- [ ] Passing test suite + fresh-clone Ubuntu 24.04/Docker verification (or honestly noted if unrun locally)
- [ ] `submission` git tag on final approved commit (only when user authorizes)
- [ ] 5-minute demo video script/outline ready (user records) + submission form fields (hours, AI tools, status per part)

## 6. 3-Day Schedule (Mon / Tue / Wed)

- **Mon 21 Dec:** Git/BMAD setup, `brief.md`, `prd.md`, `architecture.md`, stories, core package skeleton, models, policy, shellparse, trace + hash chain, tool runner.
- **Tue 22 Dec:** Docker container runner, runtime, CLI (`run`, `run-many`, `verify-trace`, `redteam`), 3 red-team attacks, unit/integration/adversarial tests, absorb any mid-way requirement change.
- **Wed 23 Dec (buffer):** Fresh-clone validation, `README.md`, `DESIGN.md`, `REDTEAM.md`, `redteam_results.json`, Muse final review fixes, `submission` tag (on approval), video demo prep.
