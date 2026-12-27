# From idea to merged

This page follows one {term}`card` from an idea to merged code, as it works today, awkward parts
included. {doc}`tasks` has the reference detail.

t3rig does the same for every project. How a project uses it is up to its `tasks.yaml` and its
people. Boxes titled "In this repository" describe how t3rig itself is developed.

```text
no column ──► Ready ──► In progress ◄──► In review ──► Done ──► commit, merge request, merge
                ▲            │               │                  (outside t3rig)
                │            ▼               ▼
                └─ a person ─── Needs answer
```

A workflow without a {term}`check` goes from In progress to Done. Answering a
question in T3 takes a card from Needs answer straight back to In progress. The column names here are
this repository's. Other projects can name them differently.

## 1. A card gets in

A card is an open issue in the tracker. **t3rig can't create one:** no `t3rig` command does it, and
neither do the pages at `t3rig run`, which only move cards and set their workflow.

| Who | How | Where it ends up |
|---|---|---|
| A person | Creates an issue in GitLab | In no column, without a workflow label, unless they set them |
| An agent the operator talks to, such as the {term}`lead` | Writes it with `glab issue create` | Whatever labels it gives |
| A planning {term}`step` | Its agent creates child cards with `glab`, if its instructions say so | The same |

A card in no column is left alone. The board page shows it under "Not started". The Ready label
approves a card, also when it's set while creating the issue.

:::{admonition} In this repository
Most cards come from a conversation: the operator tells the lead, and the lead writes the card.

- Work the operator asked for goes straight to Ready.
- The lead's own ideas stay in no column.
- The `plan` step first proposes its child cards and stops in Needs answer. Once a person agrees, it
  creates them with `workflow::spec` or `workflow::change`, in no column.

Agents use the operator's GitLab account, so GitLab names the operator as the author of every card
and comment. A 🤖 line at the top marks the ones agents wrote. t3rig's own comments start with
`t3rig`.
:::

## 2. The kind of work is chosen

A `workflow::` or `task::` label chooses what runs, and no label means `default_workflow`. Set it in
the tracker, or with the list on the card on the board page, before t3rig takes the card. Two such
labels send the card to Needs answer.

Moving the card to Ready approves it, in the tracker or on the board page. t3rig doesn't know who
moved it or whether they should have: anyone who can change the card's labels can approve it.

:::{admonition} In this repository
| Label | Steps | For |
|---|---|---|
| none, or `workflow::change` | implement → review | Small or clear work |
| `workflow::spec` | spec → challenge, approval, then `workflow::change` | A rough idea |
| `workflow::plan` | plan | A goal too big for one card |
| `task::...` | That task alone, such as `task::research` | One-off work |

Whoever writes the card picks the label, usually the lead. The lead may move work the operator asked
for to Ready by itself. A finished {term}`spec` needs the operator's yes first. These are
[the lead's instructions](https://gitlab.com/stfngrt/t3rig/-/blob/main/docs/agents/lead.md), and t3rig
doesn't enforce them.
:::

## 3. The steps run

At each poll, t3rig takes cards from the top of Ready while fewer than `max_parallel` are being
worked. The default is one, so the other Ready cards wait until that card is in Done or Needs answer.
An answered {term}`conversation` carries on at once, even if that makes one card too many.

For each step, t3rig:

1. **moves the card** to In progress, or to In review if the step is a {term}`check`.
2. **starts a fresh T3 thread** in the card's {term}`worktree`, on the branch `issue-<id>`. The first
   step makes the worktree from `origin`'s default branch. Later steps and later
   {term}`attempts <attempt>` use it as it is, and t3rig never brings it up to date.
3. **sends the task:** the project's `AGENTS.md`, the task's instructions, the card's description
   and, for most tasks, its comments.
4. **acts on the last line** of the reply ([all of them](tasks.md#how-a-step-ends)), posts the reply
   on the card and ends the thread's work. A task with `talks` can first ask questions and carry
   on in the same thread.

### `change`

1. **implement** changes the code and leaves it uncommitted.
2. **review** reads the changes. If they pass, the card goes to Done. If not, it goes back to
   implement for the next {term}`round`.

With `max_review_rounds: 2`, that's at most two reviews. If the second still finds problems, the card
goes to Needs answer.

### `spec`

1. **spec** reads the card and the code, and asks the operator what only they can decide, in
   {term}`question rounds <question round>`. t3rig posts each round on the card with the thread's
   link, and the card waits in Needs answer. The thread stays open, and the answers go to it. Its
   instructions have it agree with the operator how the result will be tested, so expect at least
   one round. Then its reply becomes the card's description, above the original text.
2. **challenge** reads only that description, and sends it back if a builder would have to guess. That
   starts spec again in a new thread, which may ask again. It sees the comments, but not the
   answers given in T3, except for what the spec says of them. A second failed check ends in
   Needs answer.
3. The card goes to **Needs answer** with its label changed to `workflow::change`. Moving it to Ready
   approves the spec and starts implement, in the same worktree.

### How a card stops

| Column | Why |
|---|---|
| Done | The last step finished |
| Needs answer | An agent asks in a conversation or ended with `T3RIG BLOCKED`, a spec waits for approval, the review limit was reached, or something went wrong: a reply without a valid last line, a failed run, wrong labels or a missing worktree |

Needs answer looks the same in GitLab for all of these. The last comment says which it is. t3rig's
pages tell questions in a conversation and specs to approve from the rest.

A conversation that waits for an answer doesn't take a place in `max_parallel`. It's the only case
in Needs answer where the step isn't over.

## 4. The operator finds out and answers

**The lead is told**, in its T3 thread, when:

- t3rig's work on a card stops in Needs answer or Done, and for each question round. If the message
  can't be sent, it isn't sent again.
- an agent waits for permission or an answer in a card's thread. The message links to the thread.
- t3rig finds a card in progress or in review that it has no record of
- t3rig's polls have failed for 10 minutes, for example because it can't reach GitLab or T3, or its
  T3 sign-in has expired and a step has to start or finish. One more message follows when a poll
  works again. Messages go through the `t3` command, not that sign-in, so they still arrive.

Each message has the card's number and link, not the reason; for failing polls it points to the
board page and t3rig's log. The last three are sent once each, also across a restart. One that can't
be sent is tried again at the next poll, as long as it still holds. One that stops holding and comes
back is sent again.

**The lead isn't told** when:

- a card has two workflow labels, so t3rig moves it to Needs answer before any step runs
- polls fail for less than 10 minutes
- a person moves or closes a card.

**The pages** show the same and more, to someone who looks.

- "Needs you" lists cards in Needs answer, permission prompts and cards t3rig has no record of. It
  doesn't list Done, although a person still has to act on those.
- For a conversation, they link to the thread but don't show the questions.
- The board page shows failed polls from the first one, and their error. "Needs you" and the paper
  don't.

**To answer questions in a conversation**, do either:

- **In T3,** reply in the thread. The card goes back to In progress by itself. t3rig doesn't copy
  the answer to the card.
- **On the card,** comment, then move it to Ready. t3rig sends the comments made since the questions
  to the thread. **Ready without a comment accepts the recommended answers,** so comment first.

**To answer any other card in Needs answer**, comment on it, then move it to Ready. Approving a spec needs
no comment.

- Its thread's work is over, so the answer has to go on the card.
- Ready starts a new attempt at the workflow's first step, whichever step stopped.
- A comment alone starts nothing, in a conversation or outside one.
- The pages can move the card, and approve a spec with one button. Comments can only be written in
  the tracker.
- To send a finished spec back, comment, change the label back to `workflow::spec`, then move the card
  to Ready.

**In the tracker, remove the old column's label when you add Ready.** Dragging does that, and so do
the pages. A card with two column labels makes every poll fail, so no card moves until it's fixed.

**To answer a permission prompt**, open the thread in T3. The card stays in its column and keeps its
place in `max_parallel` until someone does.

:::{admonition} In this repository
Only the `spec` task has `talks`. What the lead does depends on why the card stopped:

- **Questions in a conversation** are the operator's. The lead passes them on, with its view where
  that helps. Then it points the operator to the thread, or comments with their answer and moves the
  card to Ready. Without a comment it does so only if they said yes to the recommended answers.
- **A finished spec** goes to the operator for a yes.
- **Anything else in Needs answer** the lead answers itself if the code, the docs or the operator
  already did. Otherwise it asks the operator.
- **Permission prompts** are always the operator's. Every task runs in `auto` mode, so they should be
  rare.
:::

## 5. From Done to merged

t3rig's part ends at Done. It never commits, pushes, merges, closes the issue or removes the
worktree. The changes are uncommitted in the card's worktree on this machine, and `git worktree list`
shows where. The pages show neither the changes nor a merge request.

If something is wrong, comment and move the card from Done to Ready. That starts the workflow again in
the same worktree.

:::{admonition} In this repository
1. **The lead checks:** it reads the changes, runs the checks in {doc}`development` and tries the
   result if it can.
2. **It commits,** brings the branch up to date with `main`, pushes it and opens a merge request with
   `Closes #<n>`.
3. **The operator approves the merge,** each time. GitLab allows it only when the pipeline has passed.
   Merging closes the issue, and the card leaves the board.
4. **The lead removes the worktree.**
5. **Someone updates the running t3rig.** No written instruction covers this. So far the lead has done
   it each time, after the operator said yes to it along with the merge. t3rig runs from the main
   checkout, which `AGENTS.md` tells threads not to change. Until someone pulls there and restarts
   `t3rig run` (on the operator's machine, the systemd user service `t3rig`), it keeps working with
   the old code and the old `tasks.yaml`. Only `AGENTS.md` and `skills` files are read again for each
   step.
:::

A waiting `plan` card needs its child cards open and in Done. If one is merged with `Closes #<n>`
while the plan still waits for others, the plan card goes to Needs answer.

## 6. Where a person has to act

"Lead" means the lead may do it in this repository. Without a lead, all of it is the operator's.

| What | Who | Where | If nobody does |
|---|---|---|---|
| Say what's wanted | Operator | T3 (to the lead) or GitLab | There's no card |
| Move a card to Ready | Operator; lead for work the operator asked for | GitLab or the board page | It stays where it is |
| Answer questions in a conversation | Operator; the lead may pass the answer on | T3, in the card's thread, or GitLab: comment, then Ready | It stays in Needs answer with its thread open. Other cards go on |
| Answer any other card in Needs answer | Operator; lead if the answer is already known | GitLab: comment, then Ready | It stays in Needs answer. Other cards go on |
| Approve a spec | Operator; the lead then moves the card | GitLab or the board page | It stays in Needs answer. Nothing is built |
| Agree to a plan's child cards | Operator | GitLab: comment, then Ready | No child cards are created |
| Answer a permission prompt | Operator | T3, in the card's thread | The card stands still, and with `max_parallel: 1` so do all others. The lead is told once |
| Check a Done card, commit, open the merge request | Lead | Terminal and GitLab | The work stays uncommitted on this machine |
| Approve the merge | Operator | T3 (to the lead) or GitLab | The merge request stays open |
| Update the main checkout and restart t3rig | Not written down; so far the lead, after the operator's yes | Terminal | The old version keeps running |
| Renew the T3 sign-in, every 30 days | Operator | Terminal: `t3rig login` | No step can start or finish, though a conversation can go on. The board page and t3rig's own output say so, and after 10 minutes of failed polls the lead is told |
| Keep `t3rig run` running | Operator | Terminal | Nothing moves, the pages are down, and no message is sent |
