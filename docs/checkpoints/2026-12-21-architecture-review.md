CHECKPOINT: Architecture Review Fixes (Muse APPROVED WITH CHANGES)
Repo: git@github.com:Glitchers69/agentbox.git  Branch: agentbox-build  Commit: 636f0d6989070b871d85d262563b82fa93fe0122
What changed:
- Rewrote `docs/architecture.md` with all 10 Muse review fixes: clean final prose, unambiguous `attempted_calls` / `executed_calls` budget algorithm, `~/.cache/agentbox/runs/<safe_run_id>/workspace` (`0700` parent, `0777` workspace, `0666` seeded files, in-container cleanup), `O_NOFOLLOW` component-by-component path safety, streaming `1 MiB` shell cap + `fstat` read cap + `100 MiB` post-call workspace cap, container env (`HOME=/tmp`, `USER=agent`, fixed `PATH`, `PYTHONDONTWRITEBYTECODE=1`) + sanitized `run_id`, `setup.sh --dev` + strict `.venv` wrapper + multi-arch notes, config validation & exit codes/error traces, safe redteam workspace scan & honest `reach_blocked_host` evidence, and `run-many` manifest-relative paths/unique IDs/worker cap.
- Aligned `docs/brief.md` and `docs/prd.md` path-safety wording with `O_NOFOLLOW` traversal.
- Updated `docs/sprint-status.md` confirming Monday's definition of done is unchanged, and included prior checkpoint `docs/checkpoints/2026-12-21-brief-prd.md`.
Tests run: `grep -inE '(\? No|wait|better:|also reject)' docs/architecture.md` -> no matches (`CLEAN_ARCH_DOC`); no code tests yet (docs phase).
Known gaps/blockers: none.
Next step: awaiting approval of updated `docs/architecture.md` before Scrum Master stories and implementation code.
