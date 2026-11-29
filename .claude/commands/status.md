---
description: Short numbered status of the PROGRESS.md task queue
---

Read `PROGRESS.md` (and `RUN_ME.md` if it exists). Do not change any file. Print exactly four short numbered sections:

1. Done: count of `[x]` tasks, plus the last 3 completed IDs with one-line goals.
2. Next: the first `[ ]` task that is not behind an unresolved gate (ID, goal, acceptance check).
3. Blocked: every `[BLOCKED]` task with its error in one line, or "none".
4. Gates waiting on the owner: every `[GATE]` task (ID, gate G1/G2/G3, what the owner must do from RUN_ME.md), or "none".

End with the latest Trial credit log row, or "no credit check logged".
