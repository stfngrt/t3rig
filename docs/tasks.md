# Work a board

This page is for looking things up: every key of `tasks.yaml`, and how t3rig behaves in each case. If you're new, start
with [the guide](guide/start.md).

## Set up a project

[How do I start?](guide/start.md) goes through it step by step. There are two examples to copy as `tasks.yaml`:
[start.yaml](https://github.com/stfngrt/t3rig/blob/main/examples/start.yaml) is for a first project, and has what the guide shows.
[tasks.yaml](https://github.com/stfngrt/t3rig/blob/main/examples/tasks.yaml) is for looking up more settings.

- **`t3rig login`** needs the highest `mode` that your tasks use: see {doc}`permissions`.
- **`t3rig check`** contacts nothing. It warns if a program such as `glab` is missing, and says how to sign in.
- **`t3rig setup`** adds a board named `t3rig` with a column per state, and the labels, where they're missing.

`t3rig run` polls every 30 seconds and serves live pages at <http://127.0.0.1:8765/>. Ctrl-C stops
it; running threads continue, and the next `t3rig run` picks them up. Run it on one machine per
project.

(stopping)=
**Stopping takes 80 seconds at most,** whatever browsers and other programs do, and usually less than one. That's
within the 90 seconds after which systemd kills a service:

- **A change you made on the pages,** such as moving a card, gets up to a minute to finish. A new
  move, answer or choice of workflow is refused. Other changes, such as a pause, still work until the pages close.
- **A poll** gets 5 seconds. The next start takes up what it didn't finish. After Ctrl-C it can take longer:
  t3rig then waits until the program that the poll called has answered.
- **Open requests** get 5 seconds at each address, such as from a phone that's gone. Then they're cut off, and the
  log names them.

After 10 seconds, the log says what t3rig still waits for.

## The board

| State | Default label | Who moves a card here |
|---|---|---|
| `ready` | `rig-queue` | You. This is the approval |
| `running` | `in-progress` | t3rig, while a step works |
| `review` | `in-review` | t3rig, while a {term}`check` runs |
| `blocked` | `needs-answer` | t3rig, when it needs you. Answer in a comment and move the card to Ready |
| `approve` | `approve` | t3rig, when its work waits at its merge request. Only with `merge_requests` |
| `done` | `done` | t3rig, after the last step, or once the merge is live |

Name the columns to suit you under `tracker.states`. Moving a card out of its column, or closing the issue, stops the
work on it.

t3rig never merges, commits or pushes. Without `merge_requests`, it never closes issues or deletes
worktrees either: Done means every step finished, and the changes are in the card's
{term}`worktree` for you to look at (`git worktree list`). With it, see
[merge requests](#merge-requests).

Every thread gets the `AGENTS.md` from the project's folder, if there is one. Put what applies to all
work there, such as this project's rule to use T3 threads in worktrees and no subagents.

## Choose the work

Labels pick what happens to a card. Without one, it gets `default_workflow`.

- `workflow::feature` runs that workflow.
- `task::research` runs one task alone.

(specs)=
## Spec first, then build

[Which workflow for which work](guide/ask.md#which-workflow-for-which-work) and [why](ideas/checking.md#how-to-choose-a-workflow) are in the guide.
This repository's [tasks.yaml](https://github.com/stfngrt/t3rig/blob/main/tasks.yaml) has more to copy from, and {doc}`workflow` describes what
each of its steps does.

- **A workflow with `then` ends with your approval.** Its card waits in Needs answer, already labelled for the workflow named there, and Ready
  approves it.
- **A step with `writes_spec` replaces the description** with its reply, and keeps your original text word for word at the end.
- **Later steps don't see the comments from before your approval.** Everything they need has to be in the {term}`spec`.
- **`comments: false` lets a check read a spec as its builder will,** with nothing but the description.

t3rig runs no tests and has no command steps, on purpose: a builder can fix what fails and try
again. What to run is in your project's docs. Tell the builder in its instructions to run all of it, and to fix and repeat
until everything passes, before it hands over.

## A lead

[What a lead does and how to get one](guide/lead.md) is in the guide. Once `t3rig lead` has run inside a thread, t3rig messages that thread when:

- its work on a card stops in Needs answer, Approve or Done, and for each {term}`question round`;
- you comment on a card or its open merge request, on whichever host each is, unless an agent building
  it or talking on it was given the comment already;
- a question round was answered in its thread in T3;
- you [see one of its answers differently](#questions);
- you answered [its own questions](#lead-asks);
- a card's merge request was closed without merging;
- a card's thread waits for a person in T3, for a permission or an answer;
- a card has two column labels, so t3rig does nothing on it until one is removed;
- a card is in progress or in review, but t3rig has no run for it;
- its polls have failed for 10 minutes in a row, and again once a poll works.

It sends nothing when a person moves or closes a card, when a card moves between its steps, when someone pauses or resumes t3rig, or when polls
fail for less than 10 minutes. Each is sent once, also across a restart. One that
can't be sent is tried at every poll until it arrives, unless the card has moved on, and of several
about where a card is only the newest is sent. The last four are sent again if they stop and come
back, and one that holds before a lead registers is sent then. A message about Needs answer says
which it is: questions to answer, with how many there are and which the agent marked as yours, a spec to approve, the agent is blocked, no step is left that can fix a check's findings, it has more than one workflow label or an unknown one, the merge request is missing or
incomplete, a waiting merge request still can't be merged after a fix, going live didn't finish, a
text for its agent is too long for T3, or something went wrong. One about Approve
links to the merge request. One about Approve, a spec to approve or Done says if [nobody reviewed the work, or
not after the last change](#reviews), and one about Approve also which check [was skipped](#skipped-checks). The messages hold only t3rig's
own words, with the card's reference and links: no text from a card, a comment, an agent or an
error. The one with your answers to the lead's own questions is the exception: it has each question's title and your
answer, word for word.

**Your comments** are told from those of agents that post from your account by a line starting with 🤖,
which agents must put at the top or the bottom, and from t3rig's own by their start, `t3rig:` or
`t3rig ·`. A signature you only quote doesn't count. Tell your agents to sign, or the lead takes their comments for yours. Comments from other
accounts, and those from before there was a lead, aren't passed on.

**To wake the lead regularly,** set `wake_lead_minutes`. t3rig then sends it a message when it has heard
nothing from t3rig for that long, as long as a card is in any column but Done. It never interrupts a
busy lead, sends one message after a long silence, not several, and none while t3rig is
[paused](#pausing).

It wakes the lead once for the board as it is, and again only after something changed, also across a
restart: a card is new, gone, or in another column or place in the order, a step started or ended, or a
waiting merge request has a new commit, another result from its checks, or can or can't be merged now.
While an agent is at work, which may hang, the lead is woken without a change too, but the time doubles
each time: with 30 minutes, after 30, then 60, then 120. A change sets it back. An agent that waits for a
person in T3, or for a [usage limit](#usage-limits) to reset, isn't at work.


## The daily paper

[How to read and order it](guide/finished.md#read-the-paper) is in the guide. It looks back from the moment it was written, and changes nothing.

`t3rig paper` writes it from the command line. While t3rig is [paused](#pausing), the set time starts
nothing: a paper that came due is written after resume, if it's still the same day. Writing it again replaces that day's paper, and a day
with nothing to report gets a short one without an agent.

t3rig gathers the records and counts the figures. The task named `paper` in `tasks.yaml` writes the
words, in a T3 thread in its own worktree, `t3rig-paper`. It changes nothing on the board. Papers are
kept in the same database as the history, on the machine that wrote them. The command prints the
paper's date.

On a busy day the records don't fit into one T3 message. t3rig then shortens the longest texts for the
writer, and after that leaves out the least useful ones, starting with cards' early steps. Every card
and change stays in, so the figures and links are right, and the paper's own pages show the steps'
texts as always. If not even the titles, links and columns fit, no paper is written: the page says why,
and an earlier paper from that day stays.

## tasks.yaml

`tracker` takes `kind`, `repo`, `states` and, for your own server,
`host`. At the top level, `max_parallel` (default 1) is how many {term}`places <place>` there are
for cards that are worked at once, `wake_lead_minutes` is how long the {term}`lead` hears nothing
before it's woken (never without it), `cwd` is the project folder (default: the file's folder), and `worktrees: false` works
in the checkout itself, one card at a time.

`code`, also at the top level, says where the code and its merge requests are if that's not where the
board is. It takes `kind` (`github` or `gitlab`), `repo` and, for your own server, `host`. See
[code on another host](#code-elsewhere). With a tracker that hosts no code, `merge_requests` needs it, and
without it the [paper](#the-daily-paper) shows changes without links.

Each entry in `tasks` takes:

| Key | |
|---|---|
| `provider` | `claude-code` or `codex` |
| `instructions` | What to do. The card's text and comments are added to it, [shortened if they're too long](#long-texts) |
| `mode` | What it may do without asking. See {doc}`permissions` |
| `model`, `effort` | T3's defaults if left out. `effort` needs a `model` |
| `skills` | Markdown files to include in the prompt |
| `returns_to` | Makes it a {term}`check`: the earlier step it can send the card back to |
| `writes_spec: true` | Its reply, from the first `##` heading on, replaces the card's description, above the original text |
| `comments: false` | It sees only the description, not the comments |
| `waits: true` | Lets it pause until other cards are done. It can have `talks` too |
| `talks: true` | A reply without an ending line is a {term}`question round`: see below |

At the top level, `merge_requests: true` makes finished work wait at its merge request (it needs
worktrees, and `code` if the tracker hosts none), and `go_live` takes `run`, the command that brings a merged change into use, and
`check`, one that says whether it worked. `go_live` needs `merge_requests`. See below.

A workflow has `steps`, and [`reviews`](#reviews): how often each of its checks may look at a card, 2 if
it's left out. With `then`, a finished card isn't Done: it waits for your
approval, labelled for the workflow named there.

(uploads)=
`uploads`, at the top level too, lists more hosts whose [pictures](#pictures) the pages show, each with `kind` and, for your
own server, `host`. It's for a project that keeps pictures elsewhere, such as where its board was before:

```yaml
uploads:
  - kind: gitlab
```

The [Settings page](#settings) changes most of these without a pull request or a restart.

(reviews)=
### How often a card is reviewed

`reviews` in a workflow says how often each of its {term}`checks <check>` may look at a card:

```yaml
workflows:
  careful:
    steps: [implement, review, try-it]
    reviews: 1
```

| `reviews` | What happens |
|---|---|
| 0 | No check runs |
| 1 | Each check looks once. Its findings are fixed and not looked at again |
| 2 or more | Each check looks again after a fix, up to that many times in all. The findings of its last look are fixed and not looked at again. 2 is the default |

- **Each check counts its own looks.** Once they're used up, the card goes past that check, to the next step.
  So findings don't stop a card, unless its workflow has only checks and none may look again: then nobody could fix
  them, and it goes to Needs answer.
- **After your no** at the [merge request](#merge-requests), every count starts again, since the work is new.
  If the merge request can't be merged, the counts start again only from 2 up. With 1, a check that has looked
  doesn't look at that fix.
- **After your no, a later check can be [skipped](#skipped-checks)** if what it looked at hasn't changed.
- **A changed number counts from the next decision,** also for cards at work. A check that's already running
  finishes, and its findings are fixed. One that's next but hasn't started is left out if the number no longer
  allows it.
- **With 0,** the steps that aren't checks still run, and the card still waits in Approve for you. A workflow that
  has only checks can't have 0.
- **A `task::` label for a check** runs that check once, whatever the number.

(skipped-checks)=
**After your no, a later check may not be needed again,** such as a long try-out when only a test changed. The first
check after the {term}`builder` always runs again, and only it can say so. t3rig tells it which later checks looked at
the card before, and at which commit. It answers with a line right before its last one, for each check that isn't
needed, with `T3RIG DONE` or `T3RIG CHANGES`:

```text
T3RIG SKIP try-it [tests/test_reviews.py, docs/tasks.md] Only a test and its docs changed.
T3RIG DONE
```

In the brackets are the files and folders that may differ from that commit, from the repository's top folder. They're
empty if only the git history changed. When to give the line is up to the check's instructions. This repository's
`review` gives it only for tests, docs and the git history.

- **t3rig compares the files itself,** just before the later check would start, so also after the fixes for the first
  one's findings. It skips the check only if every file that differs is under a named path. A moved file counts with
  its old and its new name.
- **In every other case the check runs:** without a line, with one that can't be read or that names an unknown check or
  path, with work that isn't committed, if the commit is unknown or gone, or if git fails. A commit is known only if
  nothing was uncommitted when the check ended.
- **The first time, no check can be skipped.** A line in any other step's reply or in a comment does nothing, and each
  counts only until the check it's about looks itself, or until your next no.
- **A skip counts as a look.** With `reviews: 1`, the check doesn't look at a later fix for a conflict or a failed
  pipeline either, and t3rig then says "Not checked again" about it.

**t3rig says when a review is missing,** wherever you decide:

- **"Nobody reviewed this."** No check has looked at the card's work. You see that also in a workflow without
  checks. A check of a spec doesn't count for what's built from it.
- **"Not checked again"**, with the check's name: the builder changed something after that check last looked.
  Compare the changes with its findings. Tell your builder in its instructions to answer each finding in its report.
- **"try-it was skipped"**, with the check's name: it wasn't [needed again](#skipped-checks) after your no. The reason
  that the other check gave is beside it, except in the message to the lead.

It's in the card's comment and the message to the {term}`lead` when the card reaches Approve, waits for a spec's
approval, or reaches Done with changes. While you decide, it's also on the card's page, in "Needs you" and on the page
"Merge requests". With `worktrees: false`, t3rig can't tell whether a card in Done has changes, so it always says it. The same goes for a card without uncommitted work if the project has no remote, or
git doesn't know the remote's default branch.
t3rig writes nothing about it on the merge request itself.

(same-thread)=
### Back in the same thread

A card that goes back to a step, because of a check's findings, a no, or a merge request that can't be
merged, goes on in the thread that did it before. That thread knows the code, so it gets only what's
new: the reason, the comments since then, the merge request's new comments, and the description if that
was changed. If `AGENTS.md`, the task's instructions or its skills changed, it gets those again too. The
merge request's new comments can include the builder's own answers, since every agent posts from the same
account, and the message says so. A check always gets a new thread, so that nobody checks their own work
or with an earlier opinion.

If the old thread can't be used, the step starts in a new one with everything, and t3rig says so and why
on the card. That's when it was archived or deleted, its worktree is gone, its last run failed, it waits
for a person, the task now has another provider, model, effort or mode, or someone gave the thread itself
another provider, model or mode in T3. A worktree that's gone is made again from the card's branch,
without what wasn't committed in it, and the agent is told that.

A card that stopped in Needs answer starts a new {term}`attempt` when it's moved to Ready, with new
threads.

(merge-requests)=
## Merge requests

With `merge_requests: true`, a card's work waits at its merge request for you, and isn't done until
it's merged and live. The steps do the git work: tell them in their instructions, as this
repository's `implement` does, to commit, push the branch `issue-<n>`, open its merge request or
update the one there is, and fix what fails in its pipeline. Their prompt then allows that, and still
forbids merging, approving, closing the card and pushing anywhere else. Don't use `Closes #<n>`:
t3rig closes the card itself, at the end. On GitHub, the merge request is a pull request.

Only a merge request from the repository's own branch counts. One from a fork is ignored, even if its
branch has the same name.

When the last step has passed, t3rig looks at the card's worktree and the newest merge request from
its branch:

| What it finds | Where the card goes |
|---|---|
| An open merge request with everything committed in it | Approve, with a link to the merge request. It keeps its place |
| Changes on the branch or in the worktree, but no open merge request | Needs answer |
| Work in the worktree that isn't in the merge request: uncommitted, or not pushed | Needs answer, since you'd approve something incomplete |
| A merge request you merged already, with everything committed in it | Straight on to going live |
| Work in the worktree that a merged merge request doesn't have | Needs answer. Nothing goes live for it yet |
| No changes at all | Done, as without merge requests |

**[How to say yes or no](guide/approve.md)** is in the guide. A merge counts also while the review still runs: it then goes live once the review has
passed. If a request to GitLab or GitHub fails, it's tried again at the next poll. t3rig never
merges. If the merge request is closed without merging, the lead is told
once, and the card stays in Approve.

**After a no,** the {term}`builder` [goes on in its thread](#same-thread), without the steps before it and with a
fresh count of [reviews](#reviews), and gets the merge request's comments made since it was last started, if their author [has
access](permissions.md#who-reaches-agents). On GitHub those are the conversation, inline comments and
the texts of submitted reviews. It gets those at every
start, also one that isn't your no, so none is lost. Tell it in its
instructions to update the same merge request and resolve the threads it dealt with.
The checks then look again, except a later one if the first says that it [isn't needed](#skipped-checks) and t3rig finds only
the files changed that this allows. t3rig writes nothing about that on the merge request, so have your check say it in its
review there, as this repository's `review` does.

**Waiting merge requests are kept mergeable.** If the default branch moved on, there's a conflict or
its pipeline failed, the card goes back to the builder with that reason, once, and comes back to
Approve with a note on why. With [`reviews`](#reviews) at 0 or 1, no check looks again for that. A
pipeline that's still running is no reason. If the pipeline fails again
after the builder was started for it, or the same reason holds for the same commit after a fix, the
card goes to Needs answer instead. A passed pipeline starts that count again. Another reason in
between doesn't.

What counts, on each host:

| | GitLab | GitHub |
|---|---|---|
| The default branch moved on | Only if the project's merges must fast-forward | Only if it can stop the merge: GitHub says the branch is behind, or says "blocked" or "draft" and the default branch has commits the branch doesn't |
| Conflict | GitLab reports one | GitHub reports one |
| Failed | The newest pipeline failed | Any check on the newest commit failed or timed out |
| Running | The newest pipeline hasn't ended | No check failed, and one hasn't ended |
| Passed | The newest pipeline passed | There's at least one check, and all of them passed, were skipped or are neutral |

Anything else is no reason to go back, and doesn't count as passed: a cancelled check, one that waits
for a person, or an answer the host is still working out, such as whether there's a conflict. The card
stays in Approve, and t3rig looks again at the next poll.

**A card keeps its {term}`place`** from when its builder starts until it's merged and live, closed, or moved
to Done or to no column. So Approve counts towards `max_parallel`, and so does Needs answer once
its builder has started: after a build, and while the builder waits for answers to its questions. Both hold across a restart. With one place, the next card that builds starts from a default branch
that has the last one in it: it doesn't start, not even a step before its build, until you've merged the one
that waits. Both kinds of restart above begin at once, because the card has its place already. A merge
request closed without merging doesn't free it. A built card that starts again with a workflow that builds nothing to merge gives its place up.

**Specs and plans go on while a merge waits.** A workflow with `then`, or whose task `waits`, builds
nothing to merge. Its cards keep no place, and start when fewer cards than `max_parallel` have an agent
at work. One in Approve, or in Needs answer once its builder has started, has none. They're taken in the order of Ready,
past cards that build and still have to wait. While such an agent works, it counts towards
`max_parallel`, so a card that builds waits for it too. Only a card that has its place already doesn't:
if it goes back to its builder, both work at once.

A card whose questions are answered while every place is taken finishes that step, and its builder waits
in the running column, ahead of the cards in Ready. The board page says what it waits for.

(merge-request-states)=
### What state each is in

The page "Merge requests" lists every open one of the project, also those without a card and those from
forks. Those that wait for you come first, then the rest, each oldest first. For each it says which card
it belongs to, how long ago it was opened, what happens next, and one state. If several hold, it's the first of
these:

| State | When |
|---|---|
| In conflict, Out of date | As in the table above |
| Tests failed | As above |
| Open comments | The host wants them resolved before the merge. Where it doesn't, they aren't shown |
| Refused | The host doesn't allow the merge for another reason. The page names it, such as a draft or a missing approval, or says that the host gives none |
| Tests running | As above |
| Still being built or reviewed | Its card isn't in Approve yet, even if the host would allow the merge |
| Unknown | The host gives an answer t3rig doesn't know, or is still working it out. Also a card that isn't on the board |
| Ready for you | The host allows the merge, and all checks passed or there are none |

**What waits for you** is what's ready, a card in Needs answer, and a card in Approve with open comments or
refused: t3rig sends nobody for those two. Resolve the comments, or move the card to Ready to send it back
to the builder. "Needs you" shows the same states for the cards in Approve. It also lists those that only
have to wait, at the end, but doesn't count them in its number. It does count an unknown state.

**One without a card** has no builder, and the page says so. t3rig can't tell the lead's own small ones from
others.

**Below are the merged and closed ones,** by day, with a link to each card's page. t3rig [keeps all it has
seen](#finished-cards), and shows 50 at a time. For a merged one it says whether it's live: going live, running, going live failed, not live
yet, because the card isn't finished, or unknown, if there was no card or t3rig has no record of it.
Without `go_live`, they only say "Merged".

The states come from the code host, never from what an agent said. t3rig asks as often as it polls, but
beside the polls. If the host fails or hangs, the page keeps the last states and says how old they are,
and the board's work goes on.

(code-elsewhere)=
### Code on another host

The board can stay on one host while the code, its merge requests and its pipeline are on another. Every
combination of GitLab and GitHub works, and so do two repositories on one host:

```yaml
tracker:
  kind: gitlab
  repo: example/team/app
code:
  kind: github
  repo: example/app
merge_requests: true
```

Sign in to both `glab` and `gh`, with accounts that can read [who has
access](permissions.md#who-reaches-agents). `origin` in the project's folder must be the repository in
`code`, since cards are built from it and pushed to it. `t3rig check` warns if it isn't.

For merge requests on GitHub, t3rig makes about eight requests per poll for each card in Approve, so
around 1,000 an hour. GitHub allows an account 5,000. With several cards in Approve at once, set a longer
`--interval`. The page with [their states](#merge-request-states) adds one or two requests per poll, and
one more for every 50 open ones. They count towards a limit of their own, for GraphQL.

### Going live

With `go_live`, after a merge t3rig brings the project's {term}`main folder` up to date, by fetching
and fast-forwarding its default branch, and runs `go_live.run` there, then `go_live.check` if there is
one. Both run under your account, without a sandbox, one card at a time, in the order the merges were
seen, for up to 30 minutes each. They get the card's id in `T3RIG_CARD`, the main folder's commits
before the first try and after the update in `T3RIG_BEFORE` and `T3RIG_AFTER`, t3rig's state file in `T3RIG_STATE`, and
the path of `tasks.yaml` in `T3RIG_TASKS`.
Without `go_live`, the merge is the end.

- **If the main folder has changes, or isn't on the default branch,** t3rig stops before touching it
  and says so on the card. It never overwrites or sets anything aside.
- **Only `tasks.yaml` may have changes that aren't committed,** since the [Settings page](#settings) writes them. See
  [below](#live-settings).
- **If fetching takes longer than a minute,** t3rig stops it, so a connection that hangs can't hold up the
  other cards. That's a failed go-live, as below.
- **If going live fails,** the card goes to Needs answer, with the end of the command's output, and
  the lead is told. Nothing else goes live: later merged cards wait in Approve. Moving that card to
  Ready tries again with the newest version. Merging stays possible, because t3rig can't block
  the merge button.
- **If t3rig stops halfway,** it carries on at the same point and never runs the command twice by
  itself. Stopping t3rig also stops a go-live command that's running, and that doesn't count as a
  failure. If it was stopped while `go_live.run` ran, the next start runs the check command, or without
  one asks in Needs answer. If it was stopped during the check, the next start runs the check again.
- **Afterwards** it removes the card's worktree, but only if nothing uncommitted is in it, and says on
  the card if it kept it.

For a project that runs t3rig itself, as this one does, the go-live command can't restart the
service it runs in and see what happens. `python -m t3rig.update start --service <name>` starts a
helper in a systemd user unit of its own, which restarts that service and waits up to a minute for
one successful poll by the new version: one that handled every card without an error. If none comes,
or the restart itself fails, it stops the service, brings back the previous version in the main
folder, starts that and tells the lead. The change stays merged. `python -m t3rig.update status`,
as the check command, then says which it was, so going live stops as for any other failure.

(live-settings)=
**Changes in `tasks.yaml` that aren't committed** stay when a merge goes live, if the file is in the main folder's git:

- **If the merge doesn't change `tasks.yaml`,** the file stays as it is. One that was broken by hand stops going live.
- **If it does,** the file becomes the merged one, with the [page's settings](#settings) that differed from the last
  commit set again. If the merge changed the same setting, the page's value stays, and the message to the lead
  about Done says so. It also names a setting that's left out because the merge took out its task, its workflow or that
  workflow's checks.
- **Whole roles and workflows** that you created, changed or removed on the page are kept in the same way. Going live stops if the merge removes a role that
  a workflow of yours needs, or adds a role or workflow with the name of a new one of yours.
- **If something else in it was changed by hand,** such as `skills`, going live stops and names it,
  unless the merge has the same change. Comments and layout are no reason to stop: the merge's replace them.
- **If the result would break a rule,** going live stops, and the folder is as before.
- **Going back** to the previous version of t3rig brings back `tasks.yaml` as it was, with the settings saved since the
  merge set again. The message to the lead names what no longer fits.
- **A stop at any moment loses nothing:** the file is saved beside the state first, and the next start of `t3rig run`
  carries on. The last file that t3rig replaced stays there as `.replaced.yaml`.

**For a merge without a card,** which t3rig doesn't notice, `python -m t3rig.update pull` in the main folder brings it up to
date in the same way and says what it decided. `git pull` refuses if `tasks.yaml` has changes that aren't committed and the merge
changes it too. The command restarts nothing, and refuses while a card is going live.

## How a step ends

The last line of an agent's reply decides what happens. t3rig tells the agent which ones it can use.

| Last line | Effect |
|---|---|
| `T3RIG DONE` | On to the next step, or to Done |
| `T3RIG CHANGES` | A check sends the card back, with its findings |
| `T3RIG BLOCKED` | The card needs you |
| `T3RIG WAIT #12 #13` | A `waits` task pauses, and continues in a new thread when those cards are in Done. Keep them open until then |

Right before `T3RIG DONE` or `T3RIG CHANGES`, a check can say with a `T3RIG SKIP` line that a later check
[isn't needed again](#skipped-checks). t3rig tells it when it can.

(report)=
**The builder's report** has three headings, which t3rig asks for: "What's different", about the whole card each time, "Findings", with
what it did about each, and "Still open". The pages show them as [the card's result](#result). Instructions don't have to ask for them.

Anything else as the last line blocks the card, except for a task with `talks`. So does a failed run, except one that a
[usage limit](#usage-limits) stopped.

Once a step has ended, t3rig settles its thread, so it's in T3's Settled list. A message brings it back
if the card [returns to that step](#same-thread). The same goes for a
step that is stopped because its card was closed or moved, once its run has stopped, and for the
paper's thread. A thread that never got its task, because T3 gave it the wrong settings or no
worktree, is archived instead.

Agents see only comments from people [with access](permissions.md#who-reaches-agents). Replies are
posted on the card (up to 12,000 characters), so use a project where that's fine. On
GitLab, internal notes aren't shown to agents, and lines in a reply that GitLab would run as [quick
actions](https://docs.gitlab.com/user/project/quick_actions/) are escaped: `/label ~Ready` could
otherwise approve work.

(questions)=
### Questions

For a task with `talks: true`, a turn that completes without an ending line is a {term}`question
round`. [How to answer](guide/questions.md) is in the guide. A turn that ends while the agent's own background work, such as a test run,
still goes on isn't one: T3 calls that thread waiting, and t3rig reads only the reply after it. The thread stays open, neither settled nor archived. t3rig posts the questions on the card with the thread's link, moves
the card to Needs answer, and tells the lead.

**t3rig tells the agent how to ask,** so the task's instructions don't have to. This is plain Markdown,
which people can read in T3 and in the tracker:

```
What I looked at, in a few sentences.

### Question 1: Should `spec` get 2 reviews?
For: operator, they'd notice it
Recommended: Yes, 2. The approved spec says so.
Choices:
- Yes, 2: a second look costs about 10 minutes for each spec
- No, keep 1: what the first look misses is found in the build

Any text that explains the question, as long as needed.
```

- **`Recommended`** is required. If it starts with the exact words of a choice, it means that choice. Any other text
  becomes a choice of its own, and t3rig never guesses which one it's near to.
- **`For`** says who the agent thinks has to answer, `lead` or `operator`, and why.
- **`Choices`** are what can be picked, each with what it means after a colon. The agent is told to give
  every question for you two to four.
- **What isn't in this form** is shown whole, as one question. The same goes for a round where a number
  appears twice or a `Recommended` is missing. Nothing is lost, and the card doesn't stop for it.

**Each question is with the lead or with you.** A new round is with the {term}`lead`, which answers what it
can and passes on the rest, [by command](#lead-commands). A question goes to you by itself if there's no
lead, or if the lead has had it for 15 minutes. That time runs only while t3rig runs and isn't
[paused](#pausing). The lead can still answer until you have.

**Your answer,** by where you give it:

- **On t3rig's pages,** each question by itself.
- **In T3,** it counts for everything that's still open, and t3rig sends the answers given so far to that thread. While the agent works on it, the
  card is back in its column. t3rig doesn't copy the answer to the card.
- **On the card,** by commenting and moving it to Ready, it counts for everything that's still open too. t3rig sends
  the comments made since the questions to the same thread, with the answers given so far, and only a
  reply from a turn that began after that counts.

**Once every question has an answer,** the card goes on by itself within a few seconds. t3rig posts one comment with
each question, its answer and who gave it, and gives the agent the same text.

**Moving the card to Ready answers nothing.** While a question is open, the pages refuse it and lead to the
questions. If the card was moved in the tracker without a comment, t3rig moves it back each time. The first
time in a round, it also says on the card which questions are open.

**"I see it differently"** below an answer of the lead's posts your words on the card as your comment, and is a [decision](#decisions) of yours that replaces the lead's. They never count as an answer to another
question.

This repeats until the agent ends with a line from the table. A conversation waiting for an answer
before the build doesn't count towards `max_parallel`. A builder that waits for one does: its card keeps its
{term}`place`. Either carries on at once when it's answered. The
history gets one entry when the step ends. An empty turn still blocks the card, and so do
`T3RIG BLOCKED` and a failed turn, unless a [usage limit](#usage-limits) stopped it. Closing the card or moving it to another column stops it.

(lead-asks)=
#### The lead's own questions

The lead can ask you too, such as whether it may merge something or start new work. On the pages, its questions look
like an agent's and say "From the lead". One about a card is shown with whatever else that card needs. Any other
is an entry of its own in "Needs you".

- **You answer them only on the pages,** also in parts. Nothing else answers one: no comment, no move and no command.
  A card never waits for a question of the lead's.
- **Your answer is a yes to exactly what the question says.** The lead can't change a question that you were shown, only
  withdraw it and ask anew. An answer to a withdrawn one is refused.
- **Once a round has no open question,** t3rig sends the lead one message with each answer, also during a
  [pause](#pausing). Without a lead, it waits for the next one.
- **A question about a card ends with the card:** when it's closed, in Done or taken out of its column. A card that
  was never in a column hasn't ended.

(lead-commands)=
#### The lead's commands

Run them in the project's folder. They work while t3rig is stopped or paused too, and it goes on with the
answers once it runs.

| Command | What it does |
|---|---|
| `t3rig questions [<card>]` | Shows the open rounds, with whom each question is, and the answers so far, word for word. With a card, its agents' newest round and the lead's own about it |
| `t3rig questions --id <id>` | Shows the whole round that a question is in, open or not. `ask` gives the id |
| `t3rig answer <card> <question> --because <reason>` | Answers it with the text from stdin, or with `--accept` as recommended |
| `t3rig pass-on <card> <question>` | Gives it to you. A note for you comes from stdin. `--recommend <text>` gives the lead's own recommendation |
| `t3rig ask [--card <card>]` | Asks you [a round of the lead's own](#lead-asks), from stdin, and prints an id for each question |
| `t3rig withdraw <id>` | Takes back a question of the lead's own that isn't answered yet |
| `t3rig decide "<what>" --said "<your words>"` | Writes down what you [decided](#decisions) in T3, and prints its number. `--question <id>` fills in an answer you gave in T3 or in a comment, and `--replaces D12` names the decision it replaces |
| `t3rig decisions [<words>] [--card <card>]` | Lists the [decisions](#decisions) with these words, the newest first, and `t3rig decisions D12` shows all of one |

```sh
echo "Green, as in the logo." | t3rig answer 12 1 --because "docs/look.md"
t3rig pass-on 12 2 --choice "Yes: anyone can see it" --choice "No: only you" < /dev/null
```

- **An answer by command is always the lead's,** whoever runs the command. It's shown and posted as the
  lead's, with the reason.
- **A question marked `For: operator`** is refused without `--said "<your words>"`: what you said about it, and
  `--because` says where.
- **`pass-on` needs two to four choices.** If the agent gave none, or poor ones, the lead gives them with
  `--choice`, and they replace the agent's. A question that reaches you without choices in another way is
  shown with the recommendation and "Something else".
- **`--accept` takes no text.** With one on stdin it's refused, so that the text isn't lost.
- **`ask` takes the form that [agents use](#questions),** and nothing else: every question needs two to four choices and
  a recommendation that is one of them. The card can be any open one that isn't in Done.
- **`ask`, `withdraw` and `decide` work only in the lead's own T3 thread.** That prevents mistakes. It doesn't stop an agent that
  pretends to be the lead.

(usage-limits)=
### When Claude's usage limit is reached

If Claude's usage limit stops an agent, its card stays in its column and keeps its {term}`place`. At the
first poll two minutes after the limit has reset, t3rig tells the agent in the same thread to go on where
it stopped, so no step is repeated. The board page says when, such as "Goes on at 01:22, after the usage
limit". Nothing is posted on the card, and the lead gets no message.

- **t3rig reads the time from Claude's message,** such as "You've hit your 5-hour limit · resets 1:20am
  (Europe/Berlin)". If it can't, it tries again 30 minutes after the agent stopped. If the limit is
  reached again, it waits again, also across a restart.
- **A monthly limit without a time** puts the card in Needs answer, since only a person can raise it. So
  does any other failed run, also at one of Codex's limits.
- **To end the wait yourself,** write in the thread in T3: the agent goes on, and t3rig sends nothing.
  Moving the card to another column or closing it stops the work, as for an agent at work.
- **Each card waits for itself.** With more than one place, t3rig still starts others.

(long-texts)=
### When a card's text is too long

T3 takes at most 120,000 characters in one message, and most emoji count as two. If a step's message
would be longer, t3rig makes room in the card's older comments. It shortens them, the oldest first, and
only if that isn't enough leaves some out, again the oldest first. The message links each of those
comments and tells the agent to read only them if it needs the rest.

Always whole are the instructions, the description, the last reply of a step on the card with every
comment after it, and what t3rig adds for this step: new comments on the merge request, the results of
cards it waited for and why it's built again. Before any step has replied, only the newest comment is
sure to stay whole. If these don't fit, the card goes to Needs answer, and t3rig's comment says what
takes the most room, such as the description, the card's comments or those on its merge request.
Shorten that, then move the card to Ready.

Answers to a question round are never shortened. Comments on the card can be too long: then it goes back
to Needs answer, and its thread stays open. Shorten or delete some of the comments and move the card to
Ready, or answer in T3. On the pages, a round's answers together can have 40,000 characters, and one that
goes past that is refused at once.

(settings)=
## Settings

The page "Settings" changes how cards are worked on, without a pull request or a restart. Everything it saves is
written into `tasks.yaml`, the one place for settings.

| On the page | In `tasks.yaml` |
|---|---|
| **Cards:** how many are worked on at once, when the lead is woken, and the workflow of cards without a tag | `max_parallel`, `wake_lead_minutes`, `default_workflow` |
| **Look:** [how the pages look](#look) | `theme`, `main_color`, `light_or_dark`, `board_layout`, `text_size` |
| **Workflows:** their steps, how often [each check may look](#reviews), and what follows after your yes | `workflows.<workflow>`: `steps`, `reviews`, `then` |
| **{term}`Roles <role>`:** their instructions, provider, model, effort, what they may do, and the rarer settings | `tasks.<role>`: every key but `skills`, which is only shown |

A workflow's review rounds and a role's model and effort can be changed on the first page. "Edit" leads to the rest.
Everything else can only be changed in the file, such as the columns, `merge_requests` and `go_live`.
The page also shows the [T3 sign-in](permissions.md), with its {term}`access level`, until when it lasts and a button to
renew it at that level, and the [paired devices](#paired-devices), if t3rig has a network address.

- **A change counts** from the next decision or the next step that starts, also after a restart. Agents at
  work finish as they are. If there are fewer places than cards being worked on, none is stopped: new ones
  wait. A card that goes back to a step whose model, effort or access changed gets [a new thread](#same-thread).
- **It's written into `tasks.yaml`** in the project's {term}`main folder`. Only the lines concerned
  change: comments, order and quotes stay. An emptied setting's line goes, and a comment behind it stays.
- **An empty field** is a setting that's left out: T3's default, or never waking the lead. A workflow
  without checks has "No checks" instead of a field.
- **The rules of `tasks.yaml` count here too:** `effort` needs a model, and more than one place needs
  worktrees, and a workflow with only checks can't have 0 reviews. A refused change says why, beside its field, and saves
  nothing. As in `tasks.yaml`, t3rig can't tell whether T3
  knows a model or effort. If T3 refuses it when a step starts, the card stops in Needs answer with T3's
  reason. Correct the setting, then move the card to Ready.
- **If the file can't be changed,** the page says why and nothing is saved: it's read-only or broken, or the value is shared
  through a YAML anchor. Then change it by hand.

(look)=
### How the pages look

All of these can be left out. They count for every device, and an open page takes a change once it's loaded again.

| In `tasks.yaml` | Values, the first by default | What it does |
|---|---|---|
| `theme` | `harbour`, `pine`, `plum`, `graphite`, `clay`, `rosewood`, `onyx` | The colours, each in light and dark |
| `main_color` | the theme's own, or a colour such as `"#2b4c80"`, in quotes | Colours links and buttons, and the bar on the left except in Onyx. Its hue counts, and its lightness is set so that text stays readable |
| `light_or_dark` | `device`, `light`, `dark` | `device` follows what each device is set to |
| `board_layout` | `row`, `band` | `band` puts Needs answer and Approve above the other columns, except on a phone |
| `text_size` | `normal`, `large`, `larger` | The size of all text |

The colours of columns and states mean the same in every theme: amber always needs you, and red has failed. The
[paper](#the-daily-paper) keeps its own.

(roles-and-workflows)=
### Roles and workflows

"New role" and "New workflow" create one, and "Copy" on the page of an existing one takes over everything but its name.

- **A name** has letters, digits, `.`, `_` and `-`. It can't differ from another one's only by upper and lower case, and
  it can't be changed: make a copy with the new name, then remove the old one.
- **A workflow is edited as a diagram,** from top to bottom. Drag a step to move it, drag a role in from the left, or add one with
  "+" on a line. Click a step for "Earlier", "Later" and "Take out". With the keyboard, go to a step with Tab, move it with the up
  and down arrows and take it out with Delete. A role can be a step more than once. "Undo" takes back what isn't saved yet.
- **A dashed arrow** leads from a {term}`check` to the step it sends the card back to. Drag its tip to an earlier step to change that. It belongs
  to the role, so it counts in every workflow that has it, and the page names those. If you take the check out before saving, that
  change goes too.
- **A {term}`check` needs the role it sends work back to** as an earlier step. Creating a workflow
  without that is refused, and so is a change on a role's page that leads to one. The diagram of an existing workflow asks before it saves
  one. Such a workflow works, but if the check finds something, the card stops in Needs
  answer, since nobody could fix it. Its page and `t3rig check` warn about it.
- **What a role may do** can only be raised up to the access level of the T3 sign-in, and only on the computer t3rig runs on. The page
  asks first. A new role starts at `approval-required`. See {doc}`permissions`.
- **You can remove one that's still used.** The page first lists what changes with it, and does all of that at once after your yes:
  - A role is taken out of the steps of every workflow. One without any other step is removed too. One with 0 review rounds
    that has only checks left gets 1, or no step would run.
  - A check that sent cards back to that role isn't a check any more.
  - Nothing follows a workflow any more that was followed by a removed one. If it was the one for cards without a tag, those
    stop until they get a tag.
  - An open card with its tag stops until it gets another. A card at work goes on, and stops in Needs answer only when it gets
    to a role that's gone.
  - Without the role `paper`, nobody writes the [daily paper](#the-daily-paper).

  Only the last role can't be removed, and nothing before t3rig has read the board. If `tasks.yaml` or the list changes before your
  yes arrives, the page asks again. To undo it, see [Not in git yet](#not-in-git): bring the role or workflow back first, and then
  take each of the other changes back. A workflow comes back together with a removed one that follows it.

**Cards at work keep the steps they started with,** and what follows them, whether the change came from the page or from the file.
The next card, or a new {term}`attempt`, gets the new ones. Within those steps, a changed role counts from the next step
that starts, and a changed number of reviews from the next decision. If someone takes a role out of `tasks.yaml` that a card at work still
needs, the card stops in Needs answer and names it.

(tags)=
### Tags

A new role or workflow gets its label in the tracker, such as `workflow::careful-ui`. If that fails, it's saved all the same, and
the page shows the reason and a button "Create". The page "Tags" lists all of them, with what each does and how many
open cards have it. Their colours and descriptions can be changed there, and are kept only in the tracker.

Labels that no role or workflow has any more are under "Not used any more". t3rig never deletes one, since older cards may
have it. A card with such a label stops, as with any [label t3rig doesn't know](#choose-the-work).

(not-in-git)=
### Not in git yet

**t3rig doesn't commit your changes.** Whether they go into git is your decision. Until then
they stay in the file, also when [a merge goes live](#live-settings).

- **What differs from the last commit** says "Not in git yet", with the value in git and "Go back", which writes that one. The page
  "Not in git yet" lists it all, also new roles and workflows, and removed ones with "Bring back". Going back to steps
  without a check takes the workflow's review rounds back too. Without git, or if the file isn't in it, nothing is said.
- **A new one that you remove is gone for good,** so the page asks first.
- **A change you make in the file by hand** counts at the next start. Until then the page shows the value in use, and
  says that the file has another one, with a button for each: use the file's now, or keep the one in use and write it into the
  file. Saving keeps your other changes.
- **If the same setting changed since the page was loaded,** saving is refused and the page says so. What you typed stays.

(pausing)=
## Pausing

[How to pause and resume](guide/stop.md#stop-everything-for-a-while) is in the guide. The commands also work while t3rig isn't running. It then starts paused.

While t3rig is paused, every page says so, with since when, where that came from and which cards' agents
are still at work. t3rig keeps polling:

| | During a pause |
|---|---|
| An agent that's working | Finishes its step. Its reply is posted and the card moves on, but the next step waits |
| Cards in Ready | Stay there. That goes for new cards, answers and a no at a merge request. Only a card that was moved there with [open questions](#questions) and no comment goes back at once, since that answers nothing |
| Answers on the pages or by the lead's commands | Are kept. The card goes on after resume. Those to the lead's own questions go to the lead at once |
| "I see it differently" about an answer of the lead's | Goes on the card and to the lead. The agent gets it at once only if it's working. If it has finished its turn, the objection and its reply wait until resume |
| A card that waited for other cards, for a {term}`place` or for a [usage limit](#usage-limits) | Waits |
| An answer typed in the agent's T3 thread | The agent works on it, because t3rig can't prevent that. If the card is in Ready too, the reply waits |
| A merge request that can't be merged | Stays in Approve. It goes back to its builder after resume, if that's still needed |
| A merge | Goes live as always, also for a card in Ready after a no. A failed go-live moved to Ready is tried again |
| A card that's closed or moved away | Is dropped, and its agent is stopped |
| Messages to the {term}`lead` | Are sent, except the regular wake-up |
| The daily paper | Isn't started by the clock. The page's button and `t3rig paper` still work |

After resume, everything goes on from the board as it is then: cards start in the order Ready has, and
new worktrees start from the newest default branch. If you commented on a card and also answered its
agent in T3, the agent gets the comments, and only its reply to those counts.

There's no saved state to go back to: pausing undoes nothing, and what you change on the board meanwhile
stays changed.

## The pages

`t3rig run` serves the paper, the board, what needs you, with `merge_requests` the [merge
requests](#merge-request-states), the [decisions](#decisions), the [finished cards](#finished-cards), a [page for each card](#card-pages), the archive and the [settings](#settings) at
<http://127.0.0.1:8765/>. They update by themselves, except the settings, which show how they were when the
page was loaded. The board page shows failed polls from the first one, with their error. "Needs you" and the paper don't.

The board's bar lets you pause and change `max_parallel` with "At once". "Running" counts In progress and In review.
"Needs you" has the same number as in the navigation. While the board is open, a message appears when a card or
a question round of the lead's starts to need you, except for the card open beside it.

Each card shows its next action, its steps with links to their threads, and the lines added and removed and
files changed if the code host gives them for an open merge request. "⋯" has "Move to" and the workflow.
Choose the title or "Answer" to open the card beside the board, or over it on a phone. "Now" has what it needs,
its steps and decisions. "Description" becomes "The spec" and opens first for a spec to approve. "Comments" includes earlier questions.
The address, such as `/board?card=12`, opens it again. Escape or Back returns to the board. If a card finishes while it's open there, its
[result](#result) stays, with a link to its page.

**"New card"** writes one, at `/board?new`: a title, a text and the workflow. "Create in Ready" is your yes to it, like moving it there.

- **Your text stays** if creating fails, and leaving with an unsent text asks first.
- **A card is never created twice.** t3rig can't always tell whether a try worked. So if there's an open card with exactly the same title and
  text, you get that one, and the board says so. If the card is there but couldn't be moved to Ready, the board says so.
- **Nothing in the text acts as a command** to GitLab, as in [replies](#how-a-step-ends).

The Ready column is the queue in its order, and its first card says what it waits for,
such as "Starts when #29 is merged". So does a spec or plan further down that starts before it. `/api/board` has the same data as JSON, with the merge requests. Its `paused` is `null`, or
says `since` when t3rig is [paused](#pausing) and where that came from (`by`). Both are empty if the
pause file can't be read.

Moving a card on the board changes the tracker right away. t3rig itself fills In progress and In review, so the pages offer only the other columns. A card with two column labels can't be changed here: it's in a "Two
columns" section of its own until you remove one of them in the tracker.

"Needs you" starts with the [T3 sign-in](permissions.md) from three days before it ends, with a button to renew
it, or with what's wrong if it can't be used. It counts in the number beside "Needs you", and the board page's
bar names it. It goes away once the sign-in is renewed, also from the terminal.

Then come the cards that hold up others: those that keep the {term}`place` another card waits
for. Then come the rest, and last those that only have to wait, such as for running tests. In each part,
the longest wait is first. It counts from when the last step ended or the questions were posted. If t3rig
doesn't know that, no time is shown.

**Questions** are asked one by one, [as described above](#questions), under their card. The number at the top of the page counts the
questions that are with you, and the one beside "Needs you" counts cards. A round of the [lead's own](#lead-asks) that's about no card
counts as one there and on the board. The paper names it too. A card whose questions are all with the
lead is in neither. Below the cards is a folded list, "With the lead", where you can answer without waiting. What's answered is on
the page [Decisions](#decisions).

What agents and other people wrote is shown as formatted Markdown: cards' descriptions, comments and
questions, "Why it stopped" on the board, "What it said" in "Needs you", and what each step said, under a
paper's story. Nothing in such a text can act on the page. HTML is
shown as text, and only `http`, `https` and `mailto` links work.

(pictures)=
**Pictures** are shown if they were uploaded to the project's own {term}`tracker` or {term}`code host`, or to a host under
[`uploads`](#uploads), and the text has them as
Markdown with the full address, `![text](https://…)`, as agents write them. What GitLab and GitHub write
when you drop a file into a comment isn't shown: GitLab's short address `/uploads/…` and GitHub's `<img>` stay text. Pressing a
picture opens it in full size, in a new tab. Every other picture with a full address is a link to it, and so is
one that your browser can't load, such as from a private project. So these are the only other servers that opening a page can
contact: the tracker's, the code host's, the ones under `uploads`, and those they pass the browser on to for the file, as GitHub does. Your browser
doesn't tell them which page it was on.

On the computer t3rig runs on, the pages need no login. No other device can reach that address. To use
them from a phone or another computer, [pair it](#paired-devices). `--no-page` leaves the pages out.

(paired-devices)=
### On your phone or another computer

[How to pair one](guide/phone.md) is in the guide.

With `t3rig run --host <address>`, t3rig serves the pages at that address too, on the same port, and still at `127.0.0.1`. A name that the other device
can find works as well, such as `rig.local`: then use only that name, not the number. t3rig serves every address the name stands for, also those that come
later, and says which. The computer's plain name often stands only for `127.0.1.1`, such as on Debian. No other
device can reach that, so it counts as not there.

- **A code** ends after 5 wrong tries, by all devices together. A new `t3rig pair` replaces it.
- **Without pairing** the network address shows only the field for the code, whatever page is asked for.
- **"Settings" lists the paired devices,** with when each was paired and last used. Pages that a removed one has open ask for a code again.
- **A pairing** outlasts restarts and updates. Each project's t3rig has its own.
- **If the address isn't there yet,** such as before the network is up, or its port is taken, t3rig says so once
  and keeps trying. Cards go on meanwhile, and so do the pages on this computer.
- **On a phone,** move a card with its "Move to" list instead of dragging it.
- **`0.0.0.0` is refused:** give one address. `localhost` is the same as no `--host`, and `::1` needs no pairing,
  since only this computer reaches it.

It's plain HTTP, for a network you trust: see [what it doesn't protect against](permissions.md#network-address).

**If t3rig runs as a systemd user service,** add the option there. `systemctl --user cat t3rig` shows its
`ExecStart`. Run `systemctl --user edit t3rig` and repeat that line with `--host` at the end, after an empty
one that clears the old:

```ini
[Service]
ExecStart=
ExecStart=/home/you/.local/bin/t3rig run --host 192.0.2.10
```

Then run `systemctl --user restart t3rig`. The service doesn't have to wait for the network.
`journalctl --user -u t3rig` says when the address is served.

(card-pages)=
### A card's page

`/cards/<id>` has everything about one card: what it needs from you, its description, its steps with their
results and threads, what comes next, and its comments. "Own page" in the panel, Ctrl-click or Cmd-click on a card’s title on the board, and the card's
title in "Needs you" and in the paper lead there, and so does "Card #12" in "Merge requests". The page stays when the card has
[finished](#finished-cards).

The comments are those from [people with access](permissions.md#who-reaches-agents). They're loaded when you
open the page and after you answer. Reload it for newer ones. If the tracker can't be reached, the page says
so and shows the rest.

**You can answer its agent's questions there,** as in "Needs you": see [Questions](#questions). The page also
keeps all earlier rounds, with who answered each question: "You", with the name of a paired device,
"The lead", "In T3" or "In a comment". The [lead's own questions](#lead-asks) about the card are among them.

- **What you've picked or written stays** when the page updates or sending fails. If a question was
  answered elsewhere meanwhile, the page says so and keeps your text. Reloading the page empties it.
- **An answer belongs to the question you saw.** If that isn't open any more, or the lead has changed its choices, what
  they mean, the recommendation or the note since, it's refused. The page then shows the new question with
  nothing chosen, says that it changed, and keeps your text.
- **An answer is kept on this computer at once,** also while the tracker or T3 can't be reached. t3rig posts it
  when it can.

(result)=
**The result at a glance** is there for a card in Approve and for a finished one, also beside the board:

| Line | Where it comes from |
|---|---|
| What's different, with pictures | The builder's [last report](#report) |
| Checks | The code host. GitHub gives the names, GitLab only how the pipeline ended |
| Review | t3rig's own records, and below that what the last report says about the findings |
| Still open | The builder's last report |
| Code | The code host, with a link to the changes |

If the last report doesn't have all three headings, its beginning is shown instead. Nothing is guessed or taken from an older report. A finished
card shows the checks as t3rig last saw them, of the very commit that was merged, and leaves the line out if it never saw those.

**For other stopped cards** there's a box, for most also in "Needs you". Beside the board, the one for changes is below every tab. t3rig
posts your text as a comment, as you wrote it, and moves the card to Ready:

| The card | What you can do |
|---|---|
| Has a finished spec | Approve it, or send it back with what should change. It then goes to its author in a new thread, and nothing is built |
| Waits in Approve | Send it back to its builder with what should change. Merging stays on the code host |
| Couldn't go live | Try again. A comment is optional, since no agent reads it |
| Stopped for another reason | Send an answer |

- **An outdated answer is refused.** If there's a newer question, or the card was answered or has moved on,
  nothing is posted. The page says so, and your text stays in the box.
- **Nothing is posted twice.** If the move worked and only its answer got lost, t3rig sees that on the board. If the comment is posted
  but the card can't be moved, the page says so. Try
  again with the same text: t3rig first looks for it among the comments.
- **A spec that goes back gets its author's label first,** then your comment, and moves last. If something fails halfway, it's still in
  Needs answer. As long as it has that label, also if someone set it in the tracker, it can't be approved. To approve it after all, give it
  the label of the workflow in `then` again.
- **Approving sends no text.** With something in the box, nothing happens, and the page says why.
- **If GitLab or GitHub can't be reached,** or t3rig itself has a problem, the page says which, whether
  something was posted, and then the program's own error. Your text stays in the box.
- **The comment counts as yours,** so a text that starts with `t3rig:` or `t3rig ·`, or has a 🤖 line at the
  top or bottom, is refused. t3rig's own hidden markers are taken out.

(decisions)=
### Decisions

The page "Decisions" has what you decided and what the lead answered for you, in one row of numbers. A number such as D12 stays and
is never used again. `/decisions/12` opens one, and a card's page lists its own.

| What happens | The decision |
|---|---|
| You answer a question on the pages, or the lead answers one for you | The answer, with its question and choices |
| You answer in T3 or in a comment | Has its number at once, and says that its words are missing until the lead writes them down |
| "I see it differently" | Your text, which replaces the lead's answer |
| You approve a spec on the pages | "Approved" |
| You create a card in Ready | "Approved" |
| You move a card to Ready on the pages | "Approved" from no column or for a spec, "Sent back" from Approve, "Go on" from Needs answer, "Start again" from any other |
| You write to a stopped card, or send one or its spec back with changes | Your text |
| You decide something else in T3 | What the lead [writes down](#lead-commands) |

- **Trying again to go live** is no decision, and neither are other moves, or moves and merges on GitLab or GitHub.
- **Only what the lead wrote down** can be corrected or removed, on the page. The agents acted on the rest, so a new
  decision replaces it, and only an earlier one. The old one stays, struck through, with links both ways.
- **The search** finds decisions that have all your words in the question and the text below it, the answer, your words, the reason or the card's title, and numbers such as
  D12 and #64. As on "Done", the address holds the search.
- **The page follows new decisions,** but not while one is open there or has a text you haven't sent, so nothing you're writing is lost.
- **Answers from before** t3rig kept decisions get their numbers when it starts.

(finished-cards)=
### Finished cards

When a card is done, closed or taken off the board, t3rig keeps a copy of it on this computer. [Where to find it](guide/finished.md) is in the guide.

- **The page "Done"** shows 50 at a time. Its search finds cards that have all your words, and shows where. Comments aren't searched. The address
  holds the search, so Back, reloading and a link you share show the same list.
- **The card's page** is at `/cards/<id>`, with long texts folded. There's nothing to answer or move.
- **It's a copy** from when the card ended, and the page says when that was. What's changed or written later is
  only in the tracker. Pictures are loaded from there too: t3rig keeps no copy of
  them. A card that's opened again has its usual page, and is copied again when it ends again.
- **t3rig notices** a card that a person closed or took off the board at the second poll without it. The comments
  are fetched beside the polls. If that fails, the page says so and t3rig tries again, at most an hour later.
  Nothing else waits for it. A card that came and went while t3rig's polls failed is copied from what its steps
  say, and its description is fetched too.
- **Merge requests from before** t3rig kept them are read once, a few at a time.
- **Merge requests that ended while t3rig wasn't looking,** such as while it was stopped, are read afterwards:
  the newest ones, back to where it last read. With `--no-page`, t3rig looks for them once an hour.

t3rig never deletes a copy. The copies only feed these pages: they never start work or count as an approval.

## On this machine

`~/.local/state/t3rig` (or under `$XDG_STATE_HOME`) has a file of running work per project,
`tasks-<key>.json`, and beside it a SQLite database, `tasks-<key>.db`, readable only by you:

- `steps` has a row per finished step: card, task, round, times, result, reply and thread link. A
  thread that its card came back to has a row for each time.
- `papers` has a row per day, with the [paper](#the-daily-paper) as JSON.
- `finished_cards` has the copy of each [finished card](#finished-cards), and `merge_requests` what t3rig has
  seen of each merge request: title, link, card, state and times. `open_cards` has the open cards as last
  seen, to notice when one is gone, `request_states` how the checks of each merge request ended and its size, and `filling` how far reading the older merge requests has come.
- `devices` has a row per [paired device](#paired-devices): its name, when it was paired and last used, and a
  hash of its token. `pairing` has the hash of the newest code. Neither can be read back from its hash.
- `questions` has a row per [question](#questions), with its answer and who gave it, and `lead_rounds` the lead's own
  rounds whose answers it hasn't got yet. If an update fails, a version from before the lead could ask ends the lead's open
  questions, so they have to be asked again. No question gets an answer by that.
- `former_cards` and `former_state` are empty, unless the project's cards came from another tracker, as this repository's
  did. They say which ones t3rig mustn't ask today's tracker about, and what paired devices know the project by.

If the running-work file is lost, cards in progress are left alone until you check them and
move them back to Ready. Each poll that handles its cards without an error writes its time to a `.poll.json`, and the
update helper writes its decision to an `.update.json`. A `.pause.json` is there while t3rig is
[paused](#pausing). One that can't be read counts as paused, so damage never starts work, and resuming
removes it. A `.folder.json` has what the last update of the main folder started from, to carry it on after a stop or to go back, and
`.replaced.yaml` is the last `tasks.yaml` that t3rig [replaced](#live-settings). A `.page.json` has the network
address, for `t3rig pair`.
t3rig ignores what it doesn't know in its JSON files, so an older version can read what a newer one wrote. New kinds of run must keep that
true, or t3rig can't go back after a failed update.

## Use GitHub instead

Set `kind: github` under `tracker` and sign in with `gh`, with an account that can write to the
repository. Labels are the columns. They have no order to drag cards into, so the oldest card in Ready starts
first. To use a GitHub Projects board, where the order is the board's,
add its node ID as `project_id` (from `gh project view NUMBER --owner OWNER --format json`), and name
its **Status** options in `states`; `setup` doesn't create those. With `merge_requests`, that includes
one for `approve`. If only the code is on GitHub, see [code on another host](#code-elsewhere).

(add-a-service)=
## Add a service

A service is GitLab, GitHub or a later one. It can be a {term}`tracker`, a {term}`code host` or both, and
only its own file knows how it works. Services are part of t3rig: it doesn't load plug-ins from other
packages.

**The two contracts** are in `src/t3rig/services/boards.py`. Their docstrings say what each method must do.

| | `Board`, for a tracker | `Merging`, for a code host |
|---|---|---|
| Reads | `cards`, `card`, `comments`, `comment_url`, `own_comments`, `stored`, `labels` | `merge_request`, `merge_requests`, `every_merge_request`, `merge_request_notes`, `own_remarks`, `commit_url`, `changes_url` |
| Changes | `create`, `comment`, `move`, `update`, `close`, `setup`, `create_label`, `change_label` | Nothing |

- **Every method is needed.** Only two may do less: `setup` may create nothing, and `move` may refuse to
  put a card in no column. It then raises `TrackerError`, says what to do instead and changes nothing.
- **Never an incomplete list:** if a page of it can't be read, raise `TrackerError`. A card that's
  missing from `cards` stops the work on it.
- **Say when there's no such card:** `card` then raises `Missing`. After any other error t3rig asks again.
- **`create` never makes a second card:** it first looks for an open one with the same title and text. Like
  `comment`, it lets nothing in the text act as a command. The card has to be on the board afterwards.
- **Only comments from people with access:** if the service can't say who that is, raise `TrackerError`.
  [Whose comments reach agents](permissions.md#who-reaches-agents) depends on this alone.
- **A card's id** is letters, digits, `.`, `_` and `-`, such as `42` or `APP-12`. Its branch is
  `issue-<id>` on every code host. A merge request from a fork never counts for a card.
- **Every card and comment has a link** of its own, to any address you can open.

**To add one:**

1. Write `src/t3rig/services/<service>.py` with a class for the contract, or for both. If the service has
   a paged REST API behind a command-line program, `Forge` in `forge.py` has what GitLab and GitHub share.
2. Describe it there in a `Service`: its name, its default address, the check of its settings, the
   program it needs with the command to sign in, if any, how to connect, and which addresses are uploaded
   pictures, if the pages should show them.
3. Register it under its `kind` in `src/t3rig/services/__init__.py`: in `TRACKERS`, in `CODE_HOSTS`, or in
   both.
4. Add a stand-in for it to `TRACKER_SET` or `CODE_HOST_SET` in `tests/services/test_services.py`. Every service has
   to pass the same tests. `tests/helpers/memory_tracker.py` is the smallest example of a tracker.
5. Add it to these pages, and to [who has access](permissions.md#who-reaches-agents).
