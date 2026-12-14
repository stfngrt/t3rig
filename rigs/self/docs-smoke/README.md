# Documentation workflow smoke test

This is an opt-in live test on GitHub. It uses two fresh Claude Haiku threads,
one issue worktree and a dedicated set of labels. It posts the replies as issue
comments. Run the commands from the repository root.

## Local preparation

```sh
uv run t3rig tasks rigs/self/docs-smoke/tasks.yaml --check
```

## Live test

1. Confirm that T3 has Claude Haiku available and t3rig has access at
   `auto-accept-edits`. Confirm that GitHub has the five state labels listed
   in `tasks.yaml` and the selector `workflow::docs`. Create missing labels.
2. Open one issue titled **Document board tasks in the getting-started guide
   and CLI reference** using [the draft](issue.md). Apply `workflow::docs`
   and then `docs-test-ready`. Do not add the regular self-rig queue label.
3. Preview the queue. Verify that only the intended issue is ready and its
   workflow shows implementation followed by review.

   ```sh
   uv run t3rig tasks rigs/self/docs-smoke/tasks.yaml --preview
   ```

4. Start the scheduler and watch the issue and T3 threads. Answer any T3
   permission requests in T3.

   ```sh
   uv run t3rig tasks rigs/self/docs-smoke/tasks.yaml --interval 10
   ```

5. Stop polling with Ctrl+C after Done or Blocked. Check that implementation
   and review used different thread IDs, shared the same `issue-N` worktree,
   posted their results and archived their threads. A review request can
   trigger one fix and a fresh review. Treat Blocked as requiring inspection.
6. Find the worktree with `git worktree list`. Inspect the diff there, check
   the two-file scope and rerun `uv run sphinx-build -W -b html docs docs/_build/html`.
   Keep the worktree for human review.
