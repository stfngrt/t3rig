# Run tasks from an issue board

Use `t3rig tasks` when you want one fresh T3 thread for each assignment. A two-step change
gets an implementation thread and an independent review thread. A research ticket can finish
in one thread. Neither needs a resident lead, a role file or an OpenRig spec.

## Set up a project

Copy [the example](https://github.com/stfngrt/t3rig/blob/main/examples/tasks/project.yaml)
to your checkout as `tasks.yaml`. Set `tracker.repo` and choose the provider. The checkout
must match the repository you intend to change. Paths such as `cwd` and `skills` are relative
to the YAML file. The default `cwd` is the YAML file's directory.

1. Add the checkout to T3 Code. Sign in with `t3rig login --access auto-accept-edits` for the
   example. Use a provider available in that project. Without a `model`, T3's default provider
   must match the template. To choose another provider set both `provider` and `model`.
2. Authenticate the appropriate tracker CLI. Use an account that can comment and edit labels
   or project fields. Set `tracker.host` to a hostname for a private installation.
3. Create the five labels or Status options matching `tracker.states`. Reserve the Ready
   column for approved work. Anyone able to place a card there can initiate agent work.
4. Check the configuration and preview the board before starting the foreground scheduler.

```sh
t3rig tasks tasks.yaml --check
t3rig tasks tasks.yaml --preview
t3rig tasks tasks.yaml --interval 30
```

`--check` is local. `--preview` reads the tracker and prints the selected workflow for each
mapped card. `--once` performs one **live** poll, which can launch threads and update issues.
Run one scheduler per tracker project, on one machine. Use separate files and checkouts for
different projects. Stop polling with Ctrl+C. Running T3 threads continue. Restart with the
same command to reconnect.

## Switch trackers

For a GitLab label board, use `glab` and create one label list per state. Moving a card between
lists changes its workflow label. The scheduler reads open issues across the configured
repository, regardless of board filters. Give distinct queues distinct Ready labels.

```yaml
tracker:
  kind: gitlab
  repo: group/subgroup/app
  states: {ready: Ready, running: In progress, review: In review, blocked: Needs answer, done: Done}
```

For GitHub labels, use `gh`, change `kind` to `github` and use `owner/repo`. For a GitHub
Projects board, add its node ID from `gh project view NUMBER --owner OWNER --format json`.
Give the CLI project write access. Add the issues to the project. This adapter reads and
updates the single-select **Status** field, ignoring archived items, drafts, pull requests
and other repositories. Task selection still uses issue labels.

```yaml
tracker:
  kind: github
  repo: owner/app
  project_id: PVT_example
  states: {ready: Ready, running: In progress, review: In review, blocked: Needs answer, done: Done}
```

Omitted state mappings default to `rig-queue`, `in-progress`, `in-review`, `needs-answer`
and `done`, respectively. Use exactly one state label per issue on label boards. Conflicting
state labels stop the poll until corrected. Avoid running the OpenRig watcher against the
same queue.

## Choose work

Apply one selector before moving an issue to Ready. With the example configuration:

- `workflow::feature` starts implementation then review. This is also the default.
- `task::research` runs the research template alone.
- `workflow::project` runs the optional coordinator. It can identify child issues and
  wait for them. Each child needs independent approval.
- `task::review` runs just a review. Make sure the changes to review are available
  in the issue worktree or referenced in the issue.

Any task template can be run alone with `task::NAME`. Selectors override `default_workflow`.
An ambiguous or unknown selection moves to Blocked. Each template has `provider`
(`codex` or `claude-code`), `instructions`, optional `model`, optional `mode` (defaults to
`approval-required`) and optional `skills`, a list of Markdown files included in the prompt.
T3 runtime modes are described in {doc}`permissions`. A review instruction to avoid edits
is guidance, not an enforced read-only filesystem.

The scheduler passes the task, issue body, comments and skill text in one message. The agent's
reply is posted to the tracker (up to 12,000 characters). Use a project where this disclosure
is appropriate. The final line of a completed assistant reply controls the next step.

| Final line | Effect |
| --- | --- |
| `T3RIG DONE` | Advance one step, or move to Done at the end. |
| `T3RIG CHANGES` | A `review` returns to the preceding `implement` with the findings. After `max_review_rounds` (default 2), block for a person. |
| `T3RIG BLOCKED` | Explain the blocker on the issue and release the slot. |
| `T3RIG WAIT #12 #13` | A `coordinate` task releases its slot and resumes with child results in a fresh thread once both cards reach Done. Keep children open and on the same board. |

The names `coordinate`, `implement` and `review` enable these special transitions.
Failed runs and invalid replies block the issue. Answer in a comment and move back to Ready
to start a new workflow attempt. Moving a running card out of its expected state or closing
it withdraws the assignment on the next poll. Answer pending T3 permissions in T3.

## Execution and recovery

T3 creates or reuses the `issue-N` worktree. Threads are archived after each step. The worktree
persists across fixes and reviews. The example leaves changes there for human inspection.
Done means the configured steps completed. The scheduler does not merge, close issues, delete
worktrees, or independently verify CI. Set `worktrees: false` only for a shared checkout
with `max_parallel: 1` (the default limit).

Local execution records under `$XDG_STATE_HOME/t3rig` (default `~/.local/state/t3rig`)
remember thread IDs, steps, dependencies and pending tracker updates. A local lock prevents
duplicate schedulers sharing that state directory. Remote claims are not atomic across hosts.
A crash during a tracker write can repeat a comment. If state is lost, inspect any running
threads and worktrees before returning active cards to Ready. The scheduler flags unmatched
active cards and leaves them alone.

For a new platform, implement `Board.cards`, `comments`, `comment` and `move` in
`src/t3rig/boards.py` and register a factory in `ADAPTERS`. Return a complete snapshot of
open cards with stable numeric identifiers. Raise `TrackerError` on incomplete reads because
a missing card signals withdrawal. The scheduler has no dependency on either forge CLI.
