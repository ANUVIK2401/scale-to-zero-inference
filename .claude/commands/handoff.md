---
description: Print a short plain-text handoff summary (under 60 lines) from PROGRESS.md, RUN_ME.md, git log and results/
allowed-tools: Read, Glob, Bash(git log:*), Bash(git status:*), Bash(git remote:*), Bash(git rev-list:*), Bash(git rev-parse:*), Bash(ls:*), Bash(find:*)
---

Do not change any file, run tests, or push. Build the summary only from `PROGRESS.md`, `RUN_ME.md`, `git log` and `results/`. If a fact is not in those sources, write "not recorded". Never guess or invent numbers.

Collect with: `git log -1 --format='%h %s'`, `git status -sb`, `git remote -v`, `git rev-list --count @{u}..HEAD` (if there is no upstream, say "no upstream, GitHub push not done"), `git log -5 --format='%h %s'`, `find results -type f` (if the folder is missing or empty, say so).

Print plain text only (no markdown tables, no emoji, no em dashes), under 60 lines, in exactly these sections:

1. LATEST COMMIT: hash and subject, and whether it is pushed (pushed only if it is reachable from the upstream branch; otherwise "not pushed, N commits ahead").
2. PHASE: the current phase heading from PROGRESS.md (the first phase that still has a `[ ]`, `[GATE]` or `[BLOCKED]` task).
3. LAST 5 TASKS DONE: the last 5 `[x]` rows in PROGRESS.md order (ID and goal, one line each).
4. NEXT 3 TASKS: the next 3 `[ ]` rows that are not behind an unresolved gate (ID, goal, acceptance check).
5. BLOCKED: every `[BLOCKED]` row with its error in one line, or "none". Also list `[GATE]` rows with the owner step from RUN_ME.md.
6. LAST TEST RESULT: the most recent test result quoted in PROGRESS.md notes or the latest commit message, with its source. Otherwise "not recorded, run make test".
7. RESULTS NUMBERS: each number found in a file under `results/`, with its file path. If there is none, "none yet".
8. TRIAL CREDIT AND CARC: the latest Trial credit log row from PROGRESS.md and the CARC GPU types from Decisions, or "not recorded".
9. OPEN ISSUES: unchecked items in RUN_ME.md and any open-question or risk notes in PROGRESS.md, or "none".
10. NEXT COMMAND: the exact command to run next, such as `/next` or `/next <phase>`, or the RUN_ME.md command the owner must run first when the next task is gated.
