---
description: Run the next PROGRESS.md task, or all remaining tasks of one phase with /next <phase>
argument-hint: "[phase number, e.g. 1]"
---

Arguments: `$ARGUMENTS`

Mode:
- No argument: run exactly ONE task (the first eligible one), then stop.
- `/next <phase>` (for example `/next 2`): run the unchecked tasks of Phase `<phase>` only, in PROGRESS.md order. Stop at the end of that phase, at a `[GATE]`, or at a `[BLOCKED]` task when no later task in the phase is independent of it. Never start a task from another phase.

For each task:
1. Read `CLAUDE.md`, `PROGRESS.md`, and the `docs/ARCHITECTURE.md` sections plus the `docs/PROMPTS.md` prompt the task references. Read only the code the task touches.
2. Eligible task: first `[ ]` task (in the chosen phase, if given) that does not depend on an unresolved `[GATE]` or `[BLOCKED]` task.
3. Implement it as a small diff. If a tool fact is uncertain (KEDA, Ollama, vLLM, Terraform, Apptainer, Slurm), check official docs or `--help` and note what was checked in the task's Notes.
4. Run the task's acceptance check exactly as written, then `make test` (with `REDIS_TEST_URL` pointing at a scratch database 1-15, never database 0 or the compose one). Both must pass; quote the real result line.
5. On pass: set `[x]`, add a one-line note, add Decisions rows if any, commit only after `make test` exits 0, message `T<id>: <summary>` (no AI attribution). Push if the remote accepts it.
6. On failure: fix and retry. After 3 failed attempts set `[BLOCKED]` with the exact error and what was tried, commit, and continue only if a later task in scope is independent.
7. On a `[GATE]` (G1 GCP, G2 CARC, G3 money/sudo/outside-repo deletes/billing): prepare everything possible locally at $0, write the owner's exact commands in `RUN_ME.md`, commit, and stop.

When stopping, print exactly:
1. Tasks done this session (IDs and one-line goals).
2. Acceptance results (the real check output line per task).
3. Next task ID (and gate or block reason if it is not runnable).
4. Exact command for the next session, for example `/next 2` (or the RUN_ME.md step if a gate blocks).
