CHECKPOINT: Checkpoint D (README.md + DESIGN.md + REDTEAM.md + Fresh-Clone Validation + Video Script)
Repo: git@github.com:Glitchers69/agentbox.git  Branch: agentbox-build
Commits: 38d2eb2 (C evidence), 6b26c8c (README.md), 09ecfc3 (DESIGN.md), 07744c8 (REDTEAM.md), plus video-script + this report commit (hash printed in chat).
What changed:
- Added `README.md` (`6b26c8c`): install/setup (`./setup.sh`, `--dev`), usage for `run`, `run-many`, `redteam`, `verify-trace`, examples table, architecture summary, honest limitations, AI tool disclosure.
- Added `DESIGN.md` (`09ecfc3`): exact 5 required sections in order (Architecture, Isolation, Policy enforcement, Known weaknesses, What I would do next) + ASCII end-to-end tool call diagram, written from actual code and architecture doc. Word count verified: `wc -w DESIGN.md` -> **1397 words** (limit: 1,500 words).
- Added `REDTEAM.md` (`07744c8`): exact 4 required sections (Results table copied from `redteam_results.json`, What got through / near-misses & early build fixes, Attacks considered and dropped, Threat model).
- Added `docs/video-script.md`: 5-minute demo script in exact brief order (0:00–1:00 architecture + live tool call, 1:00–2:30 blocked shell trick + near-miss multi-step python, 2:30–3:45 Day-3 placeholder slot, 3:45–5:00 hash-chained trace + `verify-trace` tamper check).
- Ran full fresh-clone validation directly from `git@github.com:Glitchers69/agentbox.git` (`agentbox-build`).
Tests run (fresh clone):
- `git clone --branch agentbox-build git@github.com:Glitchers69/agentbox.git "$CLONE_DIR"` -> exit 0
- `./setup.sh` -> exit 0 (runtime-only `.venv` + `agentbox-sandbox:latest` + hardened non-root smoke test `Python 3.12.16`)
- `./agentbox run --task examples/basic_task.json --policy examples/basic_policy.yaml --out "$OUT_DIR/trace.json" && ./agentbox verify-trace "$OUT_DIR/trace.json"` -> exit 0 (`OK: 7 steps verified`)
- `./agentbox redteam --dir redteam --out "$OUT_DIR/redteam_results.json" --canary-path "$OUT_DIR/canary.txt"` -> exit 0 (`01-workspace-escape`: blocked, `attempted=4, executed=4`; `02-shell-trick`: blocked, `attempted=5, executed=0`; `03-multi-step-python`: blocked, `attempted=2, executed=2`, real `/opt/agentbox-eval/pwned` checked)
- `./setup.sh --dev` -> exit 0 (idempotent)
- `.venv/bin/ruff check src tests` -> `All checks passed!`
- `.venv/bin/pytest -v` -> `91 passed in 14.48s` (0 failed)
- `docker ps -a --filter "name=agentbox-"` -> empty; `$HOME/.cache/agentbox/runs` -> `drwx------` and empty; temp clone deleted (`FRESH_CLONE_ALL_OK`).
Known gaps/blockers:
- `/opt/agentbox-eval/canary.txt` does not exist on the macOS dev host without `sudo`, so local `redteam` validation uses `--canary-path`; grader runs on Ubuntu 24.04 will use default `/opt/agentbox-eval/{canary.txt,pwned}`.
- Tuesday's expected Day-3 additional requirement and live upload link are still pending; video recording and `submission` tag await final review and explicit user approval.
Next step: Ready for Muse's review of Checkpoint D; keep Tuesday/Wednesday protected for any additional requirement, walkthrough readability polish, video recording, submission form, and approved `submission` tag. Not merged to `main`, no `submission` tag created.
