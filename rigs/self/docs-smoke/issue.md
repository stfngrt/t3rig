The getting-started guide and CLI reference still describe t3rig exclusively in
terms of OpenRig seats. Help a new reader find the board-driven workflow.

- Update only the introductions in `docs/getting-started.md` and `docs/cli.md`.
- Link to the board task guide using the existing Sphinx cross-reference style.
- Explain when to use `t3rig tasks` and when to use `t3rig run`. Keep the existing
  OpenRig walkthrough and generated CLI reference intact.
- Check that `git diff --check` and the Sphinx build with warnings as errors pass.

Leave the changes in the issue worktree for inspection. No commit, push or PR.
