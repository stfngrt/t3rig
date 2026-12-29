# Work a board

t3rig works an issue {term}`board`. You move a {term}`card` to Ready; t3rig runs each {term}`step`
of its {term}`workflow` in a T3 thread of its own, posts the results on the card, and moves it along.

## Set up a project

You need T3 Code running with your checkout added as a project, and
[`glab`](https://gitlab.com/gitlab-org/cli) signed in (`glab auth login`) with an account that can
edit issues, labels and boards.

1. Copy [the example](https://github.com/stfngrt/t3rig/blob/main/examples/tasks.yaml) to the root
   of your checkout as `tasks.yaml`. Set `tracker.repo`, and each task's `provider`.
2. Sign in to T3 at the highest `mode` your tasks use:

   ```sh
   t3rig login --access auto-accept-edits
   ```

3. Check the file and create the board. `t3rig check` contacts nothing. It warns if a program such as
   `glab` is missing, and says how to sign in. `t3rig setup` adds a board named `t3rig` with a column
   per state, and the labels, where they're missing. It changes nothing that exists.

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

Name the columns to suit you under `tracker.states`. Cards are taken from the top of the Ready
column, which is the {term}`queue`. Moving a card out of its column, or closing the issue, stops the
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

An agent knows only what's on the card, so a rough idea needs a {term}`spec` before anyone builds
it. Clear work differs too, in how much a mistake would cost. This repository's
[tasks.yaml](https://github.com/stfngrt/t3rig/blob/main/tasks.yaml) has six {term}`levels <level>` to
copy from:

| Label | For | Steps |
|---|---|---|
| `workflow::small` | An exact change that's easy to undo | implement |
| none, or `workflow::change` | Other clear work | ready-check → implement → review |
| `workflow::build` | Clear work with nothing left to ask, small enough for one agent in one go, or an approved spec | implement → review |
| `workflow::careful` | Clear work where a mistake would be costly | ready-check → implement → review → try-it |
| `workflow::spec` | A rough idea, or an unknown to research | spec → challenge, your approval, then `workflow::build`: implement → review. Or `workflow::careful`, if the spec says so |
| `workflow::plan` | A goal too big for one card | Splits it into child cards that you approve one by one |

With `workflow::spec`:

1. **spec** reads the code and the card, and asks for the decisions they don't settle, in
   {term}`question rounds <question round>`. Each round is posted on the card, which waits in Needs
   answer with the thread still open. With a {term}`lead`, as here, that thread answers first, and
   "Needs you" shows you only [the questions it can't answer](#questions). Rounds go on until
   it's agreed how the result will be tested, and the spec is written. The spec says who
   decided what.
2. The spec replaces the card's description, with your original text kept word for word at the end.
   It starts with `## Summary`: at most five sentences on what you get, what you don't, and what was
   decided for you.
3. **challenge** sees only the description, as a builder will, and sends the spec back if a builder
   would have to guess, or if the summary doesn't match the rest.
4. The card waits in Needs answer with its label changed to `workflow::build`. Read the description
   and move the card to Ready to approve it. If its summary names the level careful, change the
   label to `workflow::careful` first; a {term}`lead` does that before it asks you. For changes, say
   what in a comment and swap the label back first.

Later steps don't see the comments from before your approval. Everything they need is in the spec.

`change` and `careful` start with **ready-check**, a `talks` task. It checks only that the card says
why it exists and what you asked for in your own words, that a builder wouldn't have to guess
something that changes the result, that nothing in it is untrue, and that the cards it comes after
are live. If one isn't, it waits for that by itself, without a question. What the code or the docs answer, it adds
itself. The rest it asks, with a recommended
answer: the lead answers first, and you what the lead can't. Its last reply repeats the answers and
who gave them, because the builder can't see what was said in T3. `workflow::build` skips it, since
challenge has checked the card or the lead has settled its questions already, and so does
`workflow::small`, whose cards say exactly what to change.

Each check looks only once here ([`reviews: 1`](#reviews)), unless you change that on the Settings page:
**review** in `change`, `careful` and `build`, **try-it** in `careful` and **challenge** in `spec`. What
it finds is fixed, and the lead compares the fixes with the findings.

`careful` ends with **try-it**, a second {term}`check`. It uses the result as you would, instead of
reading the code, with a throwaway project and stand-ins for the board and T3, and sends problems
back to implement.

t3rig runs no tests and has no command steps, on purpose: a builder can fix what fails and try
again. What to run is in the project's docs, here {doc}`development`, and **implement**'s
instructions tell the builder to run all of it, and to fix and repeat until everything passes,
before it hands over. It also corrects docs the change makes untrue, since a small card has no
review. **review** also searches the docs for anything the change makes untrue, reports tests or
check settings that were removed or loosened without the card asking for it, and compares the result
with your own words.

## A lead

One T3 thread can lead the work: you talk to it, it writes the cards, answers the agents' questions
first and checks what comes back, and the rig builds. Cards and their threads do the work, and the lead
is the one lasting thread. Run `t3rig lead` inside that thread, and t3rig messages it when:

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

It sends nothing when a person moves a card. Each is sent once, also across a restart. One that
can't be sent is tried at every poll until it arrives, unless the card has moved on, and of several
about where a card is only the newest is sent. The last four are sent again if they stop and come
back, and one that holds before a lead registers is sent then. A message about Needs answer says
which it is: questions to answer, with how many there are and which the agent marked as yours, a spec to approve, the agent is blocked, no step is left that can fix a check's findings, it has more than one workflow label or an unknown one, the merge request is missing or
incomplete, a waiting merge request still can't be merged after a fix, going live didn't finish, a
text for its agent is too long for T3, or something went wrong. One about Approve
links to the merge request. One about Approve, a spec to approve or Done says if [nobody reviewed the work, or
not after the last change](#reviews). The messages hold only t3rig's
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

Running `t3rig lead` in another thread hands over. What a lead may do by itself is up to your
instructions, not enforced by t3rig. This repository's are in
[docs/agents/lead.md](https://github.com/stfngrt/t3rig/blob/main/docs/agents/lead.md).

## The daily paper

The paper tells you in one short read what happened in the last 24 hours, what's stuck and what needs
you, without opening every card. Read it to catch up: it looks back, from the moment it was written,
and changes nothing. To see where things stand now, or to act, use the board or "Needs you".

It's the first page of `t3rig run`. Each headline leads to its story, and each story to the cards,
steps and changes it's about. Earlier papers stay in the list beside it, and the archive has all of
them, with a search.

Choose there when it's written: now, or every day at a set time while `t3rig run` is running.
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
- **A changed number counts from the next decision,** also for cards at work. A check that's already running
  finishes, and its findings are fixed. One that's next but hasn't started is left out if the number no longer
  allows it.
- **With 0,** the steps that aren't checks still run, and the card still waits in Approve for you. A workflow that
  has only checks can't have 0.
- **A `task::` label for a check** runs that check once, whatever the number.

**t3rig says when a review is missing,** wherever you decide:

- **"Nobody reviewed this."** No check has looked at the card's work. You see that also in a workflow without
  checks. A check of a spec doesn't count for what's built from it.
- **"Not checked again"**, with the check's name: the builder changed something after that check last looked.
  Compare the changes with its findings. Tell your builder in its instructions to answer each finding in its report.

It's in the card's comment and the message to the {term}`lead` when the card reaches Approve, waits for a spec's
approval, or reaches Done with changes. While you decide, it's also on the card's page, in "Needs you" and on the page
"Merge requests". With `worktrees: false`, t3rig can't tell whether a card in Done has changes, so it always says it. The same goes for a card without uncommitted work if the project has no remote, or
git doesn't know the remote's default branch.
t3rig writes nothing about it on the merge request itself.

**Older files keep working.** `reviews` has replaced `max_review_rounds` and `check_once`, and can't be used together
with them in one workflow. If every check is in `check_once`, that's `reviews: 1`. If only some or none are, it's the
value of `max_review_rounds`, or 2 without one.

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

**Merging it is your yes,** also while the review still runs: it then goes live once the review has
passed. t3rig's pages only [show the merge requests](#merge-request-states). They have no button to merge,
on purpose: the merge request is the one place to approve. t3rig sees the merge at its next poll, goes live, then moves the card to
Done and closes it. If a request to GitLab or GitHub fails, it's tried again at the next poll. t3rig never
merges. If the merge request is closed without merging, the lead is told
once, and the card stays in Approve.

**A no goes back to the builder:** comment on the merge request and move the card from Approve to
Ready, or say what should change on [the card's page](#card-pages). The {term}`builder` [goes on in its thread](#same-thread), without the steps before it and with a
fresh count of [reviews](#reviews), and gets the merge request's comments made since it was last started, if their author [has
access](permissions.md#who-reaches-agents). On GitHub those are the conversation, inline comments and
the texts of submitted reviews. It gets those at every
start, also one that isn't your no, so none is lost. Its
instructions say to update the same merge request and resolve the threads it dealt with. Then the
checks look again, unless `reviews` is 0, and the card is back in Approve.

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
to Done or to no column. So Approve counts towards `max_parallel`, and so does Needs answer after a
build, also across a restart. With one place, the next card that builds starts from a default branch
that has the last one in it: it doesn't start, not even its first check, until you've merged the one
that waits. Both kinds of restart above begin at once, because the card has its place already. A merge
request closed without merging doesn't free it. A built card that starts again with a workflow that builds nothing to merge gives its place up.

**Specs and plans go on while a merge waits.** A workflow with `then`, or whose task `waits`, builds
nothing to merge. Its cards keep no place, and start when fewer cards than `max_parallel` have an agent
at work. One in Approve, or in Needs answer after a build, has none. They're taken in the order of Ready,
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

Anything else blocks the card, except for a task with `talks`. So does a failed run, except one that a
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
round`. Its thread stays open, neither settled nor archived. t3rig posts the questions on the card with the thread's link, moves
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

**You answer** in one of these ways:

- **On t3rig's pages,** in "Needs you" or on [the card's page](#card-pages): pick an answer for each question, or
  "Something else" and write your own. Any answer can have a note. You can send some now and the rest later.
- **In T3,** by replying in the thread. While the agent works on it, the card is back in its column. It
  counts for everything that's still open, and t3rig sends the answers given so far to that thread.
- **On the card,** by commenting and moving it to Ready. That counts for everything that's still open too. t3rig sends
  the comments made since the questions to the same thread, with the answers given so far, and only a
  reply from a turn that began after that counts.

**Once every question has an answer,** the card goes on by itself within a few seconds. t3rig posts one comment with
each question, its answer and who gave it, and gives the agent the same text.

**Moving the card to Ready answers nothing.** While a question is open, the pages refuse it and lead to the
questions. If the card was moved in the tracker without a comment, t3rig moves it back each time. The first
time in a round, it also says on the card which questions are open.

**If you see an answer of the lead's differently,** say so with the button below it, in "Needs you" or on the card's
page, also when the card is finished. t3rig posts it on the card as your comment and always tells the
lead. The agent gets it too if it's still in that conversation. It never counts as an answer to another
question.

This repeats until the agent ends with a line from the table. A conversation waiting for an answer
before the build doesn't count towards `max_parallel`, and an answered one carries on at once. The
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
- **`ask` and `withdraw` work only in the lead's own T3 thread.** That prevents mistakes. It doesn't stop an agent that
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
  change: comments, order and quotes stay. An emptied setting's line goes, and a comment behind it stays. Saving
  "Review rounds" replaces `max_review_rounds` and `check_once`.
- **An empty field** is a setting that's left out: T3's default, or never waking the lead. A workflow
  without checks has "No checks" instead of a field.
- **The rules of `tasks.yaml` count here too:** `effort` needs a model, and more than one place needs
  worktrees, and a workflow with only checks can't have 0 reviews. A refused change says why, beside its field, and saves
  nothing. As in `tasks.yaml`, t3rig can't tell whether T3
  knows a model or effort. If T3 refuses it when a step starts, the card stops in Needs answer with T3's
  reason. Correct the setting, then move the card to Ready.
- **If the file can't be changed,** the page says why and nothing is saved: it's read-only or broken, or the value is shared
  through a YAML anchor. Then change it by hand.
- **Changes from an older t3rig,** which kept them in a file of their own, are written into `tasks.yaml` at the first start of
  `t3rig run`. Those that no longer count or fit are left out, and its output names them. If `tasks.yaml` can't be written, they
  go on counting, and the page says why.

(roles-and-workflows)=
### Roles and workflows

"New role" and "New workflow" create one, and "Copy" on the page of an existing one takes over everything but its name.

- **A name** has letters, digits, `.`, `_` and `-`. It can't differ from another one's only by upper and lower case, and
  it can't be changed: make a copy with the new name, then remove the old one.
- **Order the steps** of a workflow by dragging them, or with the arrows. A role can be a step more than once.
- **A {term}`check` needs the role it sends work back to** as an earlier step. Saving a workflow without that is refused, and so is
  changing a role if it would break a workflow that way. A workflow that's written like that in
  `tasks.yaml` still works, but its page and `t3rig check` warn about it.
- **What a role may do** can only be raised up to the access level of the T3 sign-in, and only on the computer t3rig runs on. The page
  asks first. A new role starts at `approval-required`. See {doc}`permissions`.
- **Removing one is refused while something needs it,** and the page says what: a workflow, another role, a card at work, or
  an open card with its tag that isn't in Done. The role `paper` always stays, since it writes the [daily paper](#the-daily-paper), and
  so does the workflow of cards without a tag. Until t3rig has read the board, nothing can be removed.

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

To stop t3rig's work and carry on later from the same point, press "Pause" at the top of the board page,
or run `t3rig pause`. Agents that are working finish their step, and nothing new starts until you press
"Resume" on any page or run `t3rig resume`. A pause outlasts restarts and never ends by itself. The
commands also work while t3rig isn't running. It then starts paused.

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
requests](#merge-request-states), the [finished cards](#finished-cards), a [page for each card](#card-pages), the archive and the [settings](#settings) at
<http://127.0.0.1:8765/>. They update by themselves, except the settings, which show how they were when the
page was loaded. Each card on the board shows what the tracker can't: its steps, with links
to their threads. The Ready column is the queue in its order, and its first card says what it waits for,
such as "Starts when #29 is merged". So does a spec or plan further down that starts before it. `/api/board` has the same data as JSON, with the merge requests. Its `paused` is `null`, or
says `since` when t3rig is [paused](#pausing) and where that came from (`by`). Both are empty if the
pause file can't be read.

On the board you can drag a card to another column, or use its "Move to" list. The tracker is
changed right away, so dragging a card to Ready approves it, as it does there. Moving a card that's
being worked stops its agent. t3rig itself fills In progress and In review. You can also choose a
card's workflow before it starts. A card with two column labels can't be changed here: it's in a "Two
columns" section of its own until you remove one of them in the tracker.

"Needs you" starts with the [T3 sign-in](permissions.md) from three days before it ends, with a button to renew
it, or with what's wrong if it can't be used. It counts in the number beside "Needs you", and the board page's
summary names it. It goes away once the sign-in is renewed, also from the terminal.

Then come the cards that hold up others: those that keep the {term}`place` another card waits
for. Then come the rest, and last those that only have to wait, such as for running tests. In each part,
the longest wait is first. It counts from when the last step ended or the questions were posted. If t3rig
doesn't know that, no time is shown.

**Questions** are asked one by one, [as described above](#questions), under their card. The number at the top of the page counts the
questions that are with you, and the one beside "Needs you" counts cards. A round of the [lead's own](#lead-asks) that's about no card
counts there as one, and the board's summary and the paper name it too. A card whose questions are all with the
lead is in neither. Below the cards are two folded lists: "With the lead", where you can answer without waiting,
and "Answered for you", with all the lead's answers of the last 7 days.

What agents and other people wrote is shown as formatted Markdown: cards' descriptions, comments and
questions, "Why it stopped" on the board, "What it said" in "Needs you", and what each step said, under a
paper's story. Nothing in such a text can act on the page. HTML is
shown as text, only `http`, `https` and `mailto` links work, and an image is shown as a link to it, so opening a page
contacts no other server.

On the computer t3rig runs on, the pages need no login. No other device can reach that address. To use
them from a phone or another computer, [pair it](#paired-devices). `--no-page` leaves the pages out.

(paired-devices)=
### On your phone or another computer

A {term}`paired device` on the same network can do everything the pages can do here. First give t3rig
this computer's address on the network, here `192.0.2.10`:

```sh
t3rig run --host 192.0.2.10
```

It then serves the pages there too, on the same port, and still at `127.0.0.1`. A name that the other device
can find works as well, such as `rig.local`: then use only that name, not the number. If the computer has a
firewall, it must let the port through. t3rig serves every address the name stands for, also those that come
later, and says which. The computer's plain name often stands only for `127.0.1.1`, such as on Debian. No other
device can reach that, so it counts as not there. Then, for each device:

1. Run `t3rig pair` on this computer, in the project's folder. It shows the address and a code.
2. Open the address on the device and enter the code. It opens the page you asked for, and you can bookmark it.

- **A code** works once and for 10 minutes. After 5 wrong tries, by all devices together, it ends. A new
  `t3rig pair` replaces it.
- **Without pairing** the network address shows only the field for the code, whatever page is asked for.
- **"Settings" lists the paired devices,** with when each was paired and last used, and a button that removes it.
  That works at once: pages it has open ask for a code again.
- **A pairing lasts** until you remove it or haven't used it for 90 days, also across restarts and updates. Each
  project's t3rig has its own.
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
results and threads, what comes next, and its comments. The card's title on the board, in "Needs you" and in
the paper leads there, and so does "Card #12" in "Merge requests". The page stays when the card has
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

**For other stopped cards** there's a box, for most also in "Needs you". t3rig posts your text
as a comment, as you wrote it, and moves the card to Ready:

| The card | What you can do |
|---|---|
| Has a finished spec | Approve it. There's no text box, because a comment and Ready would approve it too. For changes, comment in the tracker, change the label back and move it to Ready |
| Waits in Approve | Send it back to its builder with what should change. Merging stays on the code host |
| Couldn't go live | Try again. A comment is optional, since no agent reads it |
| Stopped for another reason | Send an answer |

- **An outdated answer is refused.** If there's a newer question, or the card was answered or has moved on,
  nothing is posted. The page says so, and your text stays in the box.
- **Nothing is posted twice.** If the comment is posted but the card can't be moved, the page says so. Try
  again with the same text: t3rig first looks for it among the comments.
- **If GitLab, GitHub or T3 can't be reached,** or t3rig itself has a problem, the page says which, whether
  something was posted, and then the program's own error. Your text stays in the box.
- **The comment counts as yours,** so a text that starts with `t3rig:` or `t3rig ·`, or has a 🤖 line at the
  top or bottom, is refused. t3rig's own hidden markers are taken out.
- **Questions that were open when t3rig was updated** to asking one by one are shown as one text, with a
  box for the answer and a button that accepts all recommended answers.

(finished-cards)=
### Finished cards

When a card is done, closed or taken off the board, t3rig keeps a copy of it on this computer. The page "Done"
lists them all, the newest first and 50 at a time.

- **Search** finds cards with all your words in their title, description or what their steps said, and shows
  where. Comments aren't searched. You can also filter by workflow and by how the card ended. The address
  holds the search, so Back, reloading and a link you share show the same list.
- **The card's page** at `/cards/<id>` starts with how and when it ended, its merge request and what the last
  step said. Then come the description, all steps and the comments, with long texts folded. There's nothing to
  answer or move.
- **It's a copy** from when the card ended, and the page says when that was. What's changed or written later is
  only in the tracker. Pictures stay links. A card that's opened again has its usual page, and is copied again
  when it ends again.
- **t3rig notices** a card that a person closed or took off the board at the second poll without it. The comments
  are fetched beside the polls. If that fails, the page says so and t3rig tries again, at most an hour later.
  Nothing else waits for it.
- **Cards and merge requests from before** t3rig kept copies are filled in once, a few at a time, for the cards
  t3rig has steps of. The pages say how many are missing. Of those, how and when they ended is only as far as
  t3rig's records say.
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
  seen, to notice when one is gone, and `filling` how far filling in the older ones has come.
- `devices` has a row per [paired device](#paired-devices): its name, when it was paired and last used, and a
  hash of its token. `pairing` has the hash of the newest code. Neither can be read back from its hash.
- `questions` has a row per [question](#questions), with its answer and who gave it, and `lead_rounds` the lead's own
  rounds whose answers it hasn't got yet. If an update fails, a version from before the lead could ask ends the lead's open
  questions, so they have to be asked again. No question gets an answer by that.

Before the database, these were in a `.history.jsonl` and a `.papers` folder. Each start of `t3rig run`
or `t3rig paper` adds what the database is missing from them, and never changes or deletes them. So an
older version still works after a failed update, though it shows only what's in those files, and what
it writes there is picked up when the newer one runs again. If both have a paper for a day, the one
written later stays.

If the running-work file is lost, cards in progress are left alone until you check them and
move them back to Ready. Each poll that handles its cards without an error writes its time to a `.poll.json`, and the
update helper writes its decision to an `.update.json`. A `.pause.json` is there while t3rig is
[paused](#pausing). One that can't be read counts as paused, so damage never starts work, and resuming
removes it. A `.settings.json` is from an older t3rig, which kept there what was
changed on the [Settings page](#settings). Once that's [in `tasks.yaml`](#settings), it's called `.settings.moved.json`. A
`.folder.json` has what the last update of the main folder started from, to carry it on after a stop or to go back, and
`.replaced.yaml` is the last `tasks.yaml` that t3rig [replaced](#live-settings). A `.page.json` has the network
address, for `t3rig pair`.
t3rig ignores what it doesn't know in its JSON files, so an older version can read what a newer one wrote. New kinds of run must keep that
true, or t3rig can't go back after a failed update.

## Use GitHub instead

Set `kind: github` under `tracker` and sign in with `gh`, with an account that can write to the
repository. Labels are the columns. To use a GitHub Projects board,
add its node ID as `project_id` (from `gh project view NUMBER --owner OWNER --format json`), and name
its **Status** options in `states`; `setup` doesn't create those. With `merge_requests`, that includes
one for `approve`. If only the code is on GitHub, see [code on another host](#code-elsewhere).

(add-a-service)=
## Add a service

A service is GitLab, GitHub or a later one. It can be a {term}`tracker`, a {term}`code host` or both, and
only its own file knows how it works. Services are part of t3rig: it doesn't load plug-ins from other
packages.

**The two contracts** are in `src/t3rig/boards.py`. Their docstrings say what each method must do.

| | `Board`, for a tracker | `Merging`, for a code host |
|---|---|---|
| Reads | `cards`, `card`, `comments`, `comment_url`, `own_comments`, `labels` | `merge_request`, `merge_requests`, `every_merge_request`, `merge_request_notes`, `own_remarks`, `commit_url` |
| Changes | `comment`, `move`, `update`, `close`, `setup`, `create_label`, `change_label` | Nothing |

- **Every method is needed.** Only two may do less: `setup` may create nothing, and `move` may refuse to
  put a card in no column. It then raises `TrackerError`, says what to do instead and changes nothing.
- **Never an incomplete list:** if a page of it can't be read, raise `TrackerError`. A card that's
  missing from `cards` stops the work on it.
- **Say when there's no such card:** `card` then raises `Missing`. After any other error t3rig asks again.
- **Only comments from people with access:** if the service can't say who that is, raise `TrackerError`.
  [Whose comments reach agents](permissions.md#who-reaches-agents) depends on this alone.
- **A card's id** is letters, digits, `.`, `_` and `-`, such as `42` or `APP-12`. Its branch is
  `issue-<id>` on every code host. A merge request from a fork never counts for a card.
- **Every card and comment has a link** of its own, to any address you can open.

**To add one:**

1. Write `src/t3rig/services/<service>.py` with a class for the contract, or for both. If the service has
   a paged REST API behind a command-line program, `Forge` in `forge.py` has what GitLab and GitHub share.
2. Describe it there in a `Service`: its name, its default address, the check of its settings, the
   program it needs with the command to sign in, if any, and how to connect.
3. Register it under its `kind` in `src/t3rig/services/__init__.py`: in `TRACKERS`, in `CODE_HOSTS`, or in
   both.
4. Add a stand-in for it to `TRACKER_SET` or `CODE_HOST_SET` in `tests/test_services.py`. Every service has
   to pass the same tests. `tests/memory_tracker.py` is the smallest example of a tracker.
5. Add it to these pages, and to [who has access](permissions.md#who-reaches-agents).
