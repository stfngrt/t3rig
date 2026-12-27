# Work a board

t3rig works an issue {term}`board`. You move a {term}`card` to Ready; t3rig runs each {term}`step`
of its {term}`workflow` in a fresh T3 thread, posts the results on the card, and moves it along.

## Set up a project

You need T3 Code running with your checkout added as a project, and
[`glab`](https://gitlab.com/gitlab-org/cli) signed in (`glab auth login`) with an account that can
edit issues, labels and boards.

1. Copy [the example](https://gitlab.com/stfngrt/t3rig/-/blob/main/examples/tasks.yaml) to the root
   of your checkout as `tasks.yaml`. Set `tracker.repo`, and each task's `provider`.
2. Sign in to T3 at the highest `mode` your tasks use:

   ```sh
   t3rig login --access auto-accept-edits
   ```

3. Create the board. This adds a board named `t3rig` with a column per state, and the labels, where
   they're missing. It changes nothing that exists.

   ```sh
   t3rig check
   t3rig setup
   ```

4. See what would happen, then start:

   ```sh
   t3rig preview
   t3rig run
   ```

`t3rig run` polls every 30 seconds and serves live pages at <http://127.0.0.1:8765/>. Ctrl-C stops
it; running threads continue, and the next `t3rig run` picks them up. Run it on one machine per
project.

## The board

| State | Default label | Who moves a card here |
|---|---|---|
| `ready` | `rig-queue` | You. This is the approval |
| `running` | `in-progress` | t3rig, while a step works |
| `review` | `in-review` | t3rig, while a {term}`check` runs |
| `blocked` | `needs-answer` | t3rig, when it needs you. Answer in a comment and move the card to Ready |
| `done` | `done` | t3rig, after the last step |

Name the columns to suit you under `tracker.states`. Cards are taken from the top of the Ready
column. Moving a card out of its column, or closing the issue, stops the work on it.

t3rig never closes issues, merges, commits or deletes worktrees. Done means every step finished: the
changes are in the card's {term}`worktree` for you to look at (`git worktree list`).

Every thread gets the `AGENTS.md` from the project's folder, if there is one. Put what applies to all
work there, such as this project's rule to use T3 threads in worktrees and no subagents.

## Choose the work

Labels pick what happens to a card. Without one, it gets `default_workflow`.

- `workflow::feature` runs that workflow.
- `task::research` runs one task alone.

(specs)=
## Spec first, then build

An agent knows only what's on the card, so a rough idea needs a {term}`spec` before anyone builds
it. This repository's [tasks.yaml](https://gitlab.com/stfngrt/t3rig/-/blob/main/tasks.yaml) has three
sizes of work to copy from:

| Label | For | Steps |
|---|---|---|
| none | Small or already clear work | implement → review |
| `workflow::spec` | A rough idea | spec → challenge, your approval, then implement → review |
| `workflow::plan` | A goal too big for one card | Splits it into child cards that you approve one by one |

With `workflow::spec`:

1. **spec** reads the code and the card, and asks you what only you can decide, in
   {term}`question rounds <question round>`. Each round is posted on the card, which waits in Needs
   answer with the thread still open. Answer in the thread, or in a comment and move the card to
   Ready. Moving it to Ready without a comment accepts the recommended answers. Rounds go on until
   it has agreed with you how the result will be tested, and written the spec.
2. The spec replaces the card's description, with your original text kept word for word at the end.
3. **challenge** sees only the description, as a builder will, and sends the spec back if a builder
   would have to guess.
4. The card waits in Needs answer with its label changed to `workflow::change`. Read the description
   and move the card to Ready to approve it. For changes, say what in a comment and swap the label
   back first.

Later steps don't see the comments from before your approval. Everything they need is in the spec.

## A lead

One T3 thread can lead the work: you talk to it, it writes the cards and checks what comes back, and
the rig builds. Run `t3rig lead` inside that thread, and t3rig messages it when:

- its work on a card stops in Needs answer or Done, and for each {term}`question round`;
- a card's thread waits for a person in T3, for a permission or an answer;
- a card is in progress or in review, but t3rig has no run for it;
- its polls have failed for 10 minutes in a row, and again once a poll works.

It sends nothing when a person moves a card, or when a card goes to Needs answer because it has two
workflow labels. Each of the last three is sent once, also across a restart, and again only if it
stops and comes back. One that can't be sent, or that holds before a lead registers, is tried at the
next poll. The messages hold only t3rig's own words, with the card's reference and links. Running
`t3rig lead` in another thread hands over. What a lead may do by itself is up to
your instructions, not enforced by t3rig. This repository's are in
[docs/agents/lead.md](https://gitlab.com/stfngrt/t3rig/-/blob/main/docs/agents/lead.md).

## The daily paper

The first page of `t3rig run` is a front page on the last 24 hours: what changed, what it means, and
what needs you. Each headline leads to its story, and each story to the cards, steps and changes it's
about. Earlier papers stay in the list beside it, and the archive has all of them, with a search.

Choose there when it's written: now, or every day at a set time while `t3rig run` is running.
`t3rig paper` writes it from the command line. Writing it again replaces that day's paper, and a day
with nothing to report gets a short one without an agent.

t3rig gathers the records and counts the figures. The task named `paper` in `tasks.yaml` writes the
words, in a T3 thread in its own worktree, `t3rig-paper`. It changes nothing on the board. Papers are
kept next to the history, on the machine that wrote them.

## tasks.yaml

`tracker` takes `kind`, `repo`, `states` and, for your own server, `host`. At the top level,
`max_parallel` (default 1) limits how many cards are worked at once, `cwd` is the project folder
(default: the file's folder), and `worktrees: false` works in the checkout itself, one card at a
time.

Each entry in `tasks` takes:

| Key | |
|---|---|
| `provider` | `claude-code` or `codex` |
| `instructions` | What to do. The card's text and comments are added to it |
| `mode` | What it may do without asking. See {doc}`permissions` |
| `model`, `effort` | T3's defaults if left out. `effort` needs a `model` |
| `skills` | Markdown files to include in the prompt |
| `returns_to` | Makes it a {term}`check`: the earlier step it can send the card back to |
| `writes_spec: true` | Its reply, from the first `##` heading on, replaces the card's description, above the original text |
| `comments: false` | It sees only the description, not the comments |
| `waits: true` | Lets it pause until other cards are done |
| `talks: true` | A reply without an ending line is a {term}`question round`: see below |

A workflow has `steps`, and `max_review_rounds` (default 2): how often its checks may be run before a
card that still needs changes is blocked. With `then`, a finished card isn't Done: it waits for your
approval, labelled for the workflow named there.

## How a step ends

The last line of an agent's reply decides what happens. t3rig tells the agent which ones it can use.

| Last line | Effect |
|---|---|
| `T3RIG DONE` | On to the next step, or to Done |
| `T3RIG CHANGES` | A check sends the card back, with its findings |
| `T3RIG BLOCKED` | The card needs you |
| `T3RIG WAIT #12 #13` | A `waits` task pauses, and continues in a new thread when those cards are in Done. Keep them open until then |

Anything else, or a failed run, blocks the card, except for a task with `talks`.

Once a step has ended, t3rig settles its thread, so it's in T3's Settled list. The same goes for a
step that is stopped because its card was closed or moved, once its run has stopped, and for the
paper's thread. A thread that never got its task, because T3 gave it the wrong settings or no
worktree, is archived instead.

Replies are posted on the card (up to 12,000 characters), so use a project where that's fine. On
GitLab, internal notes aren't shown to agents, and lines in a reply that GitLab would run as [quick
actions](https://docs.gitlab.com/user/project/quick_actions/) are escaped.

### Questions

For a task with `talks: true`, a turn that completes without an ending line is a {term}`question
round`. Its thread stays open, neither settled nor archived. t3rig posts the questions on the card with the thread's link, moves
the card to Needs answer, and tells the lead. Answer either way:

- **In T3,** by replying in the thread. While the agent works on it, the card is back in its column.
- **On the card,** by commenting and moving it to Ready, here or on t3rig's board page. t3rig sends
  the comments made since the questions to the same thread. Without a comment, it tells the agent to
  go with its recommended answers, unless the agent is already working on an answer from T3.

This repeats until the agent ends with a line from the table. A conversation waiting for you doesn't
count towards `max_parallel`, and an answered one carries on at once. The history gets one line when
the step ends. A failed or empty turn still blocks the card, and so does `T3RIG BLOCKED`. Closing the
card or moving it to another column stops it.

## The pages

`t3rig run` serves the paper, the board, what needs you and the archive at <http://127.0.0.1:8765/>.
They update by themselves. Each card on the board shows what the tracker can't: its steps, with links
to their threads. `/api/board` has the same data as JSON.

On the board you can drag a card to another column, or use its "Move to" list. The tracker is
changed right away, so dragging a card to Ready approves it, as it does there. Moving a card that's
being worked stops its agent. t3rig itself fills In progress and In review. You can also choose a
card's workflow before it starts.

There's no login, so only this machine can change anything. `--host` serves the pages on another
address of this machine, where anyone who can reach it can read them, and nobody can change the
board. `--no-page` leaves them out.

## On this machine

`~/.local/state/t3rig` (or under `$XDG_STATE_HOME`) has a file of running work per project, and a
`.history.jsonl` with one line per finished step: card, task, round, times, result, reply and thread
link. If the running-work file is lost, cards in progress are left alone until you check them and
move them back to Ready.

## Use GitHub instead

Set `kind: github` and sign in with `gh`. Labels are the columns. To use a GitHub Projects board,
add its node ID as `project_id` (from `gh project view NUMBER --owner OWNER --format json`), and name
its **Status** options in `states`; `setup` doesn't create those.

## Add another tracker

Implement `Board` in `src/t3rig/boards.py` and register it in `ADAPTERS`.
