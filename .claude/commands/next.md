---
description: Execute the next unchecked PROGRESS.md tasks until a gate, a hard block, or the end of the phase
---

Run the task queue autonomously.

1. Read `CLAUDE.md`, `PROGRESS.md`, and the `docs/ARCHITECTURE.md` sections plus the `docs/PROMPTS.md` prompt referenced by the next task. Read only the code that task touches.
2. Pick the first task with status `[ ]`, top to bottom. Skip a `[ ]` task only if it depends on a `[GATE]` or `[BLOCKED]` task that is not done; then take the next independent one. Never start a task that sits after an unresolved gate it depends on.
3. Implement it in a small diff. If a tool fact is uncertain (KEDA, Ollama, vLLM, Terraform, Apptainer, Slurm), check official docs or `--help` and note what was checked in the task's Notes.
4. Run the task's acceptance check exactly as written, then `make test` (once it exists). Both must pass. Paste the real result line in your update.
5. On pass: set status `[x]`, add a one-line note (check result, anything decided), add Decisions rows if any, then commit everything for that task as `T<id>: <summary>` (no AI attribution lines). Push if a remote exists.
6. On failure: fix and retry. After 3 failed attempts set `[BLOCKED]`, write the exact error and what was tried in Notes, commit, and continue with the next task that does not depend on it.
7. On a `[GATE]` task (G1 GCP, G2 CARC, G3 money/sudo/outside-repo deletes/billing): prepare everything that can be done locally at $0, write the owner's exact commands in `RUN_ME.md`, commit, and stop.
8. At the end of a phase (G4): print a 5-line summary (done, key check results, decisions, open issues, next), then continue into the next phase unless its first task is a gate.
9. Updates to the owner stay short and numbered: task done, check result, next task.

Stop when you hit a gate, a block with no independent alternative, or the end of the current phase that the owner named (if any). $ARGUMENTS
