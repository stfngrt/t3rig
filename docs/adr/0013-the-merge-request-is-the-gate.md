# The merge request is the gate

**Status:** accepted (2026-12-27, #22); changes what {doc}`../tasks` ruled out: agents commit and
push, and t3rig closes cards and removes worktrees

Until now a card ended at Done with its changes uncommitted, and the lead committed, pushed, opened
the merge request and cleaned up. The operator wants a factory that carries a card from Ready to
merged and running, while they stay in control of what goes wrong and why: "proof and gating is in
the MR before it gets merged."

- **The agent runs the checks, iterates and handles the merge request** (operator). The project's
  docs say what to run, and the builder's instructions say to run all of it and fix what fails.
  t3rig runs no tests and has no command steps: a first version had them, and they were removed.
  GitLab's pipeline is the independent check, since the project can't merge until it has passed.
- **Steps may commit, push the card's own branch and open its merge request.** The prompt allows
  that only with `merge_requests: true`, and still forbids merging, approving, closing the card and
  pushing anywhere else. This can't be enforced: the agents use the operator's account.
- **The merge request is the gate** (operator). There's no approval page or button in t3rig. A card
  waits in a new column, Approve, and doesn't count towards `max_parallel`. Merging is the yes. A
  move back to Ready is a no: the builder starts again with the comments made on the merge request
  since the last build. A merge while the review still runs is a yes too. t3rig never merges.
- **t3rig keeps a waiting merge request mergeable.** If the default branch moved on, there's a
  conflict or its pipeline failed, the builder starts again once for that reason. A second failed
  pipeline in a row needs a person, whatever other reason came in between, after "one try at fixing, then stop and explain".
- **t3rig closes the card** after the merge, once it's live, and removes the card's worktree if
  nothing in it is uncommitted. Merge requests don't use `Closes #<n>`, so a card stays open until
  it's really done, and a waiting `plan` counts a child that t3rig closed as done.
- **Going live is the project's own command** (operator), run under the operator's account without a
  sandbox, in the project's main folder, one card at a time. t3rig only fast-forwards that folder and
  stops if it has changes or is on another branch, so it never overwrites anything. A failure stops
  every later card from going live until that card is moved to Ready again. t3rig keeps the phase in
  its state file, so after a restart it never runs the command twice by itself: it runs the check
  command, or asks. A command that ends because t3rig is being stopped hasn't failed: updating t3rig
  itself stops it during its own check.
- **t3rig updates itself through a helper** (`t3rig.update`) in a systemd user unit of its own,
  because a service can't restart itself and see the result. The helper keeps the new version only
  if it starts and polls without an error within a minute. Otherwise it resets the main folder to
  the previous version, restarts
  that and tells the lead. So the previous version must be able to read the state file: t3rig
  ignores keys it doesn't know there, and new kinds of run have to keep that true.
- **GitLab only.** `t3rig check` refuses `merge_requests` for other trackers. Without it, a card
  ends at Done as before.

**Consequence:** a person still approves every spec and every merge, but no longer commits, pushes or
cleans up. What's done is what's merged and live, not what's in a worktree.
