# A per-task seat gets a thread per task

**Status:** superseded by {doc}`ADR 0010 <0010-the-board-is-the-interface>`; was accepted (#33); supersedes ADR 0001 for per-task seats; where task threads start is
superseded by ADR 0009

{doc}`ADR 0001 <0001-seats-are-threads>` made a seat one T3 thread, found by its
title. That piled context from every issue into the worker seats' threads. Seats named in
`per_task` in `rig.t3rig.yaml` now get a new thread per task: dev.impl one per issue, which lives
through its fix rounds, and dev.review one per review round. A task thread's title is the
seat's session name plus the task (`dev-impl@self #18`, `dev-review@self #18 r2`), so it is
still found by title. The lead starts them with `t3rig send --new --task`, archives an issue's
task threads when it closes, and links them in the closing comment. Long-lived seats (here
dev.lead and dev.pm) keep one thread as in ADR 0001. Task threads start in the project root and
work in the issue's `.worktrees/<n>`, because T3's own worktrees sit outside the repo where the
seats' installed skills and the rig's paths aren't available. `max_parallel` (1 for now) limits how
many issues a per-task seat works at once.
