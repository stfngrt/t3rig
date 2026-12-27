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

A workflow without a {term}`check` goes from In progress to Done. The column names here are this repository's. Other projects can name them differently.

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

For each step, t3rig:

1. **moves the card** to In progress, or to In review if the step is a {term}`check`.
2. **starts a fresh T3 thread** in the card's {term}`worktree`, on the branch `issue-<id>`. The first
   step makes the worktree from `origin`'s default branch. Later steps and later
   {term}`attempts <attempt>` use it as it is, and t3rig never brings it up to date.
3. **sends the task:** the project's `AGENTS.md`, the task's instructions, the card's description
   and, for most tasks, its comments.
4. **acts on the last line** of the reply ([all of them](tasks.md#how-a-step-ends)), posts the reply
   on the card and archives the thread.

### `change`

1. **implement** changes the code and leaves it uncommitted.
2. **review** reads the changes. If they pass, the card goes to Done. If not, it goes back to
   implement for the next {term}`round`.

With `max_review_rounds: 2`, that's at most two reviews. If the second still finds problems, the card
goes to Needs answer.

### `spec`

1. **spec** reads the card and the code. If it needs a decision from a person, it lists its questions
   and the card goes to Needs answer. Its thread is archived, so the answers go on the card, and a new
   thread starts over with them. Otherwise its reply becomes the card's description, above the
   original text.
2. **challenge** reads only that description, and sends it back if a builder would have to guess. Here
   too, a second failed check ends in Needs answer.
3. The card goes to **Needs answer** with its label changed to `workflow::change`. Moving it to Ready
   approves the spec and starts implement, in the same worktree.

### How a card stops

| Column | Why |
|---|---|
| Done | The last step finished |
| Needs answer | An agent asked something, a spec waits for approval, the review limit was reached, or something went wrong: a reply without a valid last line, a failed run, wrong labels or a missing worktree |

Needs answer looks the same on the board for all of these. The last comment says which it is.

## 4. The operator finds out and answers

**The lead is told** when t3rig finishes with a card and puts it in Needs answer or Done. The message
in its T3 thread has the card's number, column and link, not the reason. If it can't be sent, it isn't
sent again.

**The lead isn't told** when:

- an agent waits for permission in T3
- a card has two workflow labels, so t3rig moves it to Needs answer before any step runs
- t3rig finds a card in progress that it has no record of
- t3rig can't reach GitLab or T3, or its T3 sign-in has expired
- a person moves or closes a card.

**The pages** show more, but only to someone who looks: nothing is sent.

- "Needs you" lists cards in Needs answer, permission prompts and cards t3rig has no record of. It
  doesn't list Done, although a person still has to act on those.
- The board page shows failed polls. "Needs you" and the paper don't.

**To answer a card**, comment on it, then move it to Ready.

- Comment first. t3rig reads the comments when it starts a step, and a comment alone starts nothing.
- The pages can move the card, and approve a spec with one button. Comments can only be written in
  the tracker.
- Ready starts a new attempt at the workflow's first step, whichever step stopped.
- To send a finished spec back, comment, change the label back to `workflow::spec`, then move the card
  to Ready.

**In the tracker, remove the old column's label when you add Ready.** Dragging does that, and so do
the pages. A card with two column labels makes every poll fail, so no card moves until it's fixed.

**To answer a permission prompt**, open the thread in T3. The card stays in its column and keeps its
place in `max_parallel` until someone does.

:::{admonition} In this repository
Every task runs in `auto` mode, so permission prompts should be rare. The lead answers what it can
from the code, the docs or what the operator already said. It brings the rest to the operator in its
T3 thread. Permission prompts are always the operator's.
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
5. **The operator updates the running t3rig.** It runs from the main checkout, which threads mustn't
   change, and the lead's instructions don't mention this step. Until someone pulls there and restarts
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
| Answer a question | Operator; lead if the answer is already known | GitLab: comment, then Ready | It stays in Needs answer. Other cards go on |
| Approve a spec | Operator; the lead then moves the card | GitLab or the board page | It stays in Needs answer. Nothing is built |
| Agree to a plan's child cards | Operator | GitLab: comment, then Ready | No child cards are created |
| Answer a permission prompt | Operator | T3, in the card's thread | The card stands still, and with `max_parallel: 1` so do all others. The lead isn't told |
| Check a Done card, commit, open the merge request | Lead | Terminal and GitLab | The work stays uncommitted on this machine |
| Approve the merge | Operator | T3 (to the lead) or GitLab | The merge request stays open |
| Update the main checkout and restart t3rig | Operator | Terminal | The old version keeps running |
| Renew the T3 sign-in, every 30 days | Operator | Terminal: `t3rig login` | No step can start or finish. Only the board page and t3rig's own output say so |
| Keep `t3rig run` running | Operator | Terminal | Nothing moves, the pages are down, and no message is sent |
