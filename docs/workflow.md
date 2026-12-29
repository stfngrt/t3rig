# From idea to running

This page follows one {term}`card` from an idea to running code, as it works today, awkward parts
included. {doc}`tasks` has the reference detail.

t3rig does the same for every project. How a project uses it is up to its `tasks.yaml` and its
people. Boxes titled "In this repository" describe how t3rig itself is developed.

```{raw} html
:file: workflow-overview.html
```

A card that can't go on waits in **Needs answer**, which the overview doesn't show. If its agent asks
questions, answering them brings it back, best on t3rig's page "Needs you". Otherwise move it to Ready, after
commenting if there's something to answer.

Cards and their threads do the work, one for each step. The {term}`lead` is the one lasting thread: it answers the agents'
questions first and passes on to the operator only what it can't.

The overview shows this repository, which has merge requests and going live switched on. Without
them, a card ends at Done after its last step, with the changes uncommitted in its worktree. A
workflow without a {term}`check` skips In review. Other projects can name the columns differently.

## 1. A card gets in

A card is an open issue in the tracker. **t3rig can't create one:** no `t3rig` command does it, and
neither do the pages at `t3rig run`, which only show, move and answer cards and set their workflow.

| Who | How | Where it ends up |
|---|---|---|
| A person | Creates an issue in GitLab | In no column, without a workflow label, unless they set them |
| An agent the operator talks to, such as the {term}`lead` | Writes it with `glab issue create` | Whatever labels it gives |
| A planning {term}`step` | Its agent creates child cards with `glab`, if its instructions say so | The same |

A card in no column is left alone. The board page shows it under "Not started". The Ready label
approves a card, also when it's set while creating the issue.

:::{admonition} In this repository
Most cards come from a conversation: the operator tells the lead, and the lead writes the card.
A simple change they ask for, such as a setting, needs none: the lead makes it in a small pull
request, and merges that itself once its checks pass.

- Work the operator asked for goes straight to Ready, the {term}`queue`, with a comment that quotes their
  yes.
- A topic with open questions gets a {term}`planning thread` first, which hands its result to the
  lead.
- The lead's own ideas stay in no column.
- The `plan` step first proposes its child cards and stops in Needs answer. Once a person agrees, it
  creates them with `workflow::spec` or `workflow::change`, in no column.

Agents use the operator's accounts on GitLab and GitHub, so both name the operator as the author of
every card, merge request and comment. A 🤖 line at the top marks the ones agents wrote. t3rig's own
comments start with `t3rig`.
:::

## 2. The kind of work is chosen

A `workflow::` or `task::` label chooses what runs, and no label means `default_workflow`. Set it in
the tracker, or with the list on the card on the board page, before t3rig takes the card. Two such
labels send the card to Needs answer.

Moving the card to Ready approves it, in the tracker, on the board page or on the card's own page.
t3rig doesn't know who moved it or whether they should have: anyone who can change the card's labels
can approve it.

:::{admonition} In this repository
| Label | Steps | For |
|---|---|---|
| `workflow::small` | implement | An exact change in one area that's easy to undo, and that a test or the pipeline covers |
| none, or `workflow::change` | ready-check → implement → review | Anything else that's clear, or in doubt |
| `workflow::careful` | ready-check → implement → review → try-it | Work where a mistake could lose work or data, stop all cards, merge or go live wrongly, or widen what agents may do |
| `workflow::build` | implement → review | An approved spec, or a card whose open questions the lead settled in its description, small enough for one agent in one go. Not if a mistake would be costly: that's `careful` |
| `workflow::spec` | spec → challenge, approval, then `workflow::build` or `workflow::careful` | A rough idea, or an unknown to research |
| `workflow::plan` | plan | A goal too big for one card |
| `task::...` | That task alone, such as `task::research` | One-off work |

The label is the card's {term}`level`. How unclear the work is decides its planning, and how risky
it is decides its checking, an idea from OpenRig's `planning-dial.md` and `sdlc-conventions.md`. The
lead picks it by a written rule and says why on the card. The operator can always change it. The
steps never do: a builder that finds the work bigger or riskier than its level stops and says which
one fits.

The lead may move work the operator asked for to Ready by itself. A finished {term}`spec` needs the
operator's yes first. These are [the lead's
instructions](https://github.com/stfngrt/t3rig/blob/main/docs/agents/lead.md), and t3rig doesn't
enforce them.
:::

## 3. The steps run

**Ready is the {term}`queue`.** At each poll, t3rig takes cards from its top while one of the
`max_parallel` {term}`places <place>` is free. The default is one, and the page
[Settings](tasks.md#settings) can change it at any time.

- **With `merge_requests`,** a card keeps its place from when its {term}`builder` starts until it's
  merged and live, closed or withdrawn (moved to Done or to no column, for example). In Approve it
  still has it, and in Needs answer after a build too. So with one place, the next card starts from a
  default branch that has the last one in it. It also means that while a merge request waits for the
  operator, no other card that builds starts, not even its first check.
- **A card that builds nothing to merge,** such as a spec or a plan, needs no place. It starts when fewer
  cards than `max_parallel` have an agent at work, past cards in Ready that wait for a place. So specs
  and plans go on while a merge waits.
- **Before its build,** or without one, a card takes a place only while an agent works on it. One that waits for answers
  or for a spec's approval holds nobody up. When its answers come, the {term}`conversation` carries on
  at once, even if that makes one card too many, but its builder waits for a place, in In progress. It
  goes before the cards in Ready.
- **A card that has a place never waits for one:** after a no in Approve, or an answer in Needs answer
  after a build, it starts at once.
- **Without `merge_requests`,** the other Ready cards wait until the card is in Done or Needs answer.

The board page shows the queue in its order, and says what its first card waits for, such as "Starts
when #29 is merged", and the same for a spec or plan that starts before it.

**While t3rig is [paused](tasks.md#pausing),** none of this starts: agents finish the step they're at, and
the next one waits until someone resumes. So do answers and a no that were moved to Ready. Merges still go
live.

For each step, t3rig:

1. **moves the card** to In progress, or to In review if the step is a {term}`check`.
2. **starts a T3 thread** in the card's {term}`worktree`, on the branch `issue-<id>`. The first
   step makes the worktree from `origin`'s default branch. Later steps and later
   {term}`attempts <attempt>` use it as it is, and t3rig never brings it up to date. If the card comes
   back to a step, that step [goes on in its old thread](tasks.md#same-thread) and is sent only what's
   new. Only a check gets a fresh thread each time.
3. **sends the task:** the project's `AGENTS.md`, the task's instructions, the card's description
   and, for most tasks, its comments from [people with access](permissions.md#who-reaches-agents).
   If that's too long for one T3 message, [older comments are shortened](tasks.md#long-texts).
4. **acts on the last line** of the reply ([all of them](tasks.md#how-a-step-ends)), posts the reply
   on the card and ends the thread's work. A task with `talks` can first ask questions and carry
   on in the same thread. An agent that Claude's usage limit stopped [goes on by
   itself](tasks.md#usage-limits) after the reset.

### `small`, `change`, `careful` and `build`

1. **ready-check** (only in `change` and `careful`) asks what a builder would otherwise guess, in
   {term}`question rounds <question round>`. If a card it comes after isn't live yet, it waits for that first,
   by itself. Its last reply repeats the answers, and says whether the lead or the operator gave each.
2. **implement** changes the code, runs every check in {doc}`development` and fixes what fails
   until they all pass. t3rig runs no checks itself. In this repository it then commits, pushes
   `issue-<n>`, opens or updates the merge request, and fixes what fails in its pipeline. It also
   corrects docs the change makes untrue. A `small` card has only this step.
3. **review** (not in `small`) reads the branch against `main` and the merge request's text and
   proof, and compares them with the operator's own words and the docs. It posts its review on the
   merge request, each problem on the line it's about. If they pass, the card moves on. If not, it goes
   back to implement, in the same thread, which fixes each problem, answers it and resolves its comment.
   The review doesn't look again after that, with `reviews: 1` as here.
4. **try-it** (only in `careful`) uses the result as the operator would, instead of reading the code.
   It works with a throwaway project, state, board and T3 on this machine, never the real ones, and
   reports what it did, what it saw and what it couldn't try, also on the merge request. Problems go
   back to implement, and then the card goes on to Approve.

Each looks [as often as the workflow's `reviews` allows](tasks.md#reviews): here once, unless the operator
changes that on the page Settings. If the builder changed something after a check's last look, or nobody reviewed the
work, as in `small`, the card's comment, the message to the lead and t3rig's pages say so in Approve. The lead compares
the fixes with the findings, or reads work that nobody reviewed itself, before it asks for the merge. GitHub's checks still have to pass.

### `spec`

1. **spec** reads the card and the code, and asks for the decisions they don't settle, in
   {term}`question rounds <question round>`. It researches unknowns outside the project first. t3rig
   posts each round on the card with the thread's link, and the card waits in Needs answer until every
   question is answered. The thread stays open, and the answers go to it. Its instructions have it agree in a round how the
   result will be tested, so expect at least one. Then its reply becomes the card's description,
   above the original text.
2. **challenge** reads only that description, and sends it back if a builder would have to guess. That
   goes back to spec's own thread, which knows its answers and may ask again. Then the spec goes on to the
   operator with "Not checked again", since challenge looks only once here too.
3. The card goes to **Needs answer** with its label changed to `workflow::build`. Moving it to Ready
   approves the spec and starts implement, in the same worktree. The spec's summary names the level
   for the build. If that's careful, the lead changes the label to `workflow::careful` before it asks
   the operator, and approving starts with ready-check instead.

### How a card stops

| Column | Why |
|---|---|
| Done | The last step finished, without `merge_requests` or without changes; or the merge is live |
| Approve | The last step finished, and all the work is in an open merge request |
| Needs answer | An agent asks in a conversation or ended with `T3RIG BLOCKED`, a spec waits for approval, a check's findings have no step left to fix them, the merge request is missing or incomplete, a waiting merge request still can't be merged or its pipeline failed again after a fix, going live didn't finish, [a text is too long](tasks.md#long-texts) for T3, or something went wrong: a reply without a valid last line, a failed run other than [at a usage limit](tasks.md#usage-limits), wrong labels or a missing worktree |

Needs answer looks the same in GitLab for all of these. The last comment says which it is. t3rig's
pages tell questions in a conversation, specs to approve and a failed go-live from the rest.

## 4. The operator finds out and answers

**An example:** how [card #18](https://gitlab.com/stfngrt/t3rig/-/work_items/18) went, in t3rig's words of today.

| | What happens | What t3rig tells the lead |
|---|---|---|
| 1 | The lead moves the card to Ready, with the operator's yes in a comment | |
| 2 | `ready-check` asks three questions. t3rig posts them on the card | "card #18 is now in Needs answer: its agent asks questions. It asks 3 questions", with the card's link |
| 3 | The operator accepts all three recommendations. The lead puts the answers on the card and moves it to Ready | |
| 4 | t3rig passes them to the same thread, which finishes. `implement` opens the merge request | |
| 5 | `review` finds a mistake and says so on the merge request. `implement` fixes it | Nothing: the card only went back a step |
| 6 | The second `review` passes | "card #18 is now in Approve, at its merge request", with both links |
| 7 | The operator decides, and the merge request is merged. t3rig goes live, moves the card to Done and closes it | "card #18 is now in Done", with the card's link |

Now the lead would answer first in step 3, by command, and pass on only what it can't settle. The operator would
answer that on the page, the card would go on by itself, and the merge request,
on GitHub, would list its answers. There would be no second review in step 6: the card would go to Approve
after the fix, and the message would add "Not checked again: the builder changed something after review ran".
A comment from the operator would also reach the lead, as below.

**The lead is told**, in its T3 thread, when:

- t3rig's work on a card stops in Needs answer, Approve or Done, and for each question round. One
  about Approve links to the merge request. One about Approve, a spec to approve or Done says if nobody reviewed the
  work, or not after the last change. A
  card with two workflow labels or an unknown one, which
  t3rig moves to Needs answer, counts too.
- the operator comments on a card or its open merge request, with a link to the comment. Agents post
  from the same account, so t3rig leaves out comments with a 🤖 line at the top or bottom, and its own.
  It also leaves out those a builder or a conversation was already given, those from other accounts and
  those from before there was a lead.
- questions were answered in a card's thread in T3, with the thread's link.
- the operator sees one of the lead's answers differently, with the card's link.
- the operator answered the lead's own questions, with each question's title and the answer word for word.
- a card's merge request was closed without merging, once.
- an agent waits for permission or an answer in a card's thread. The message links to the thread.
- a card has two column labels. The message names both columns.
- t3rig finds a card in progress or in review that it has no record of
- t3rig's polls have failed for 10 minutes, for example because it can't reach GitLab, GitHub or T3, or its
  T3 sign-in has expired and a step has to start or finish. One more message follows when a poll
  works again. Messages go through the `t3` command, not that sign-in, so they still arrive.

Each message about a card has its number and a link. One about Needs answer also says why, in t3rig's
own words, as under [How a card stops](#how-a-card-stops). The details are in the card's last comment.
For failing polls it points to the board page and t3rig's log. Apart from the answers to the lead's own questions, no message holds text from a card, a
comment or an answer.

Each is sent once, also across a restart. One that can't be sent is tried again at every poll until it
arrives, or until it no longer holds because the card has moved on. One that stops holding and comes
back is sent again.

**The lead is woken** when it has heard nothing from t3rig for `wake_lead_minutes` and there's a card in
any column but Done. A busy lead is woken once it's idle, and a long silence gives one wake-up. It then
looks for anything stuck. If nothing changes after that, it's woken again only while an agent is at work,
after twice the time each time. {doc}`tasks` says what counts as a change. While t3rig is paused, it isn't
woken.

**The lead isn't told** when polls fail for less than 10 minutes, a person moves or closes a card, a
card moves between its steps, or someone pauses or resumes t3rig.

**The pages** show the same and more, to someone who looks.

- "Merge requests" lists the open ones, also without a card, with [the state each is really
  in](tasks.md#merge-request-states), what happens next and who does it, and all that were
  merged or closed, with whether they're live.
- "Done" lists [every finished card](tasks.md#finished-cards), with a search. Its page stays readable.
- [Each card has a page](tasks.md#card-pages) with its description, steps and comments, where it can be
  answered. The titles on the other pages lead there.
- Where the operator decides about finished work, "Needs you", "Merge requests" and the card's page say if [nobody
  reviewed it, or not after the last change](tasks.md#reviews).
- "Needs you" starts with the cards that hold up others, and says how long each has waited. It lists cards in Needs answer, cards in Approve with their merge request's state and link,
  permission prompts, cards t3rig has no record of and cards with two column labels.
- The board page shows a card with two column labels once, in a "Two columns" section before the
  other columns, with both names. The section is there only while there is such a card.
- For a conversation, "Needs you" and the card's page show the questions that are with the operator one by one, with
  choices, and apart from them those the lead has or answered. "Needs you" also lists all the lead's answers of the last 7 days.
- The board page shows failed polls from the first one, and their error. "Needs you" and the paper
  don't.
- "Settings" shows and changes the {term}`roles <role>`, the workflows and their {term}`tags <tag>`, the number of places and
  the lead's wake-ups. {doc}`tasks` has [the details](tasks.md#settings).
- Every page says when t3rig is paused, since when, and which agents are still at work.

**To answer questions in a conversation**, do one of these:

- **On t3rig's pages,** pick or write an answer to each question in "Needs you" or on the card's page, and send
  them, all at once or in parts. Once none is open, the card goes on by itself, with a comment that says who answered what.
- **In T3,** reply in the thread. The card goes back to In progress by itself. t3rig doesn't copy
  the answer to the card.
- **On the card,** comment, then move it to Ready. t3rig sends the comments made since the questions
  to the thread, and only the reply to them counts. **Ready without a comment answers nothing:** t3rig moves the
  card back and says which questions are open.

The lead answers first, with t3rig's commands, and passes on what it can't. What it hasn't dealt with after 15 minutes goes to
the operator by itself. {doc}`tasks` has [the details](tasks.md#questions).

**The lead's own questions,** such as whether it may merge, are on the same pages, marked "From the lead". They're
answered only there, and the answers go to the lead's thread. {doc}`tasks` has [the details](tasks.md#lead-asks).

**To answer any other card in Needs answer**, comment on it, then move it to Ready. Approving a spec needs
no comment.

- Its thread's work is over, so the answer has to go on the card.
- Ready starts a new attempt at the workflow's first step, whichever step stopped.
- A comment alone starts nothing, in a conversation or outside one. The lead is told of it.
- The card's page does both in one go: it posts the comment and moves the card. It approves a spec with
  one button. "Needs you" has the box too, but not for specs.
- To send a finished spec back, comment, change the label back to `workflow::spec`, then move the card
  to Ready.

**In the tracker, remove the old column's label when you add Ready.** Dragging does that, and so do
the pages. A card with two column labels stands still until one is left, while the others go on: t3rig
starts, posts and moves nothing on it. An agent already running on it may finish, and its result is
handled once one label is left. If that's a column t3rig didn't put the card in, that counts as a
move by a person, which can stop its work. t3rig doesn't guess which column was meant, and its pages can't fix it.

**To answer a permission prompt**, open the thread in T3. The card stays in its column and keeps its
{term}`place` until someone does.

:::{admonition} In this repository
The `spec` and `ready-check` tasks have `talks`. Section 6 says who answers what. Also:

- **Questions in a conversation** the lead answers first, by the rule under "A card asks questions" in its
  instructions. The operator can object on t3rig's pages at once, or at the merge request, which lists the lead's answers.
- **A comment from the operator,** without a 🤖 line, can answer a question or ask for changes on a merge
  request. It's never a yes to new work, a spec, a plan, a merge, publishing or what agents may do.
- **The lead asks for a yes on the pages.** An answer there is a yes to exactly what the question says. Only publishing
  and what agents may do are asked in T3.
:::

## 5. From Approve to merged and live

Without `merge_requests`, t3rig's part ends at Done. The changes are uncommitted in the card's
worktree, and committing, merging and cleaning up are up to people. If something is wrong, comment and
move the card from Done to Ready. That starts the workflow again in the same worktree.

With it, as in this repository, the card waits in **Approve** at its merge request, which says what
the operator asked for in their own words, what's different for them, the proof and what wasn't
checked. In this repository it also lists the questions the lead answered. GitHub's checks are the
independent check: nothing can be merged until they have passed. {doc}`tasks` has the details.

A project's code and merge requests can be on another host than its board: `code` in `tasks.yaml` says
where. The way of a card is the same. Here, the board is on GitLab, and the code and
its merge requests (pull requests) are on GitHub.

- **Is it ready?** The page "Merge requests" says so, or what's in the way.
- **Yes:** merge it, or tell the lead to, such as by answering its question on the page. At its next poll t3rig goes live, then moves the card to
  Done, closes it and removes its worktree if nothing in it is uncommitted.
- **No:** comment on the merge request, then move the card to Ready on the board. Or say what should change
  on the card's page and press "Send back with changes". The builder goes on in
  its thread with those comments, updates the same merge request, and the checks after it look again, unless `reviews` is 0. The card still
  has its place, so this never waits.
- **Meanwhile** t3rig keeps the merge request mergeable: if `main` moved on and that stops the merge, there's a conflict or the
  pipeline failed, the card goes back to the builder once for that reason. That fix is reviewed only if the workflow's `reviews` is 2 or more, which
  it isn't here.

:::{admonition} In this repository
Going live restarts the running t3rig on the new version, through the helper `t3rig.update`, in the
main checkout (the systemd user service `t3rig`). If the new version doesn't start, or doesn't poll without an error within a minute,
the previous one runs again, the lead is told, and the card waits in Needs answer. The change stays
merged: undoing it is an ordinary card.
:::

A waiting `plan` card needs its child cards in Done, or finished and closed by t3rig. One that was
reopened and is back on the board counts by its column. If one is
merged with `Closes #<n>` while the plan still waits for others, the plan card goes to Needs answer.

## 6. Where a person has to act

t3rig's pages work on the computer it runs on and on [paired devices](tasks.md#paired-devices).

"Lead" means the lead may do it in this repository, but never on a card's page: what's posted there
counts as the operator's. Without a lead, all of it is the operator's.

| What | Who | Where | If nobody does |
|---|---|---|---|
| Say what's wanted | Operator | T3 (to the lead) or GitLab | There's no card |
| Move a card to Ready | Operator; lead for work the operator asked for or approved | GitLab or the board page | It stays where it is |
| Answer questions in a conversation | Lead; operator for those it can't answer | The lead by command. The operator on the page Needs you or the card's page, in T3 in the card's thread, or on GitLab: comment, then Ready | After 15 minutes the lead's go to the operator. Then it stays in Needs answer with its thread open. Other cards go on |
| Answer any other card in Needs answer | Operator; lead if the answer is already known | GitLab: comment, then Ready. The operator also on the card's page | It stays in Needs answer. Other cards go on, unless it was built already: then it keeps its place, and with `max_parallel: 1` they wait, except specs and plans |
| Answer the lead's own questions | Operator | The page Needs you or the card's page | The lead waits. Cards go on |
| Approve a spec | Operator; the lead then moves the card | GitLab or the board page. The operator also on the card's page | It stays in Needs answer. Nothing is built |
| Agree to a plan's child cards | Operator | The card's page, or GitLab: comment, then Ready | No child cards are created |
| Answer a permission prompt | Operator | T3, in the card's thread | The card stands still, and with `max_parallel: 1` so do all others. The lead is told once |
| Remove a second column label | Operator or lead | GitLab | The card stands still, and keeps its place if it has one. Otherwise other cards go on. The lead is told once |
| Approve the merge | Operator; the lead merges when told to | GitHub, or to the lead: its question on the pages, or T3 | The card waits in Approve, t3rig keeps its merge request mergeable, and with `max_parallel: 1` only specs and plans start |
| Say no to a merge request | Operator; the lead may move the card | GitHub: comment on the merge request. Then GitLab or the board page: move the card to Ready. The operator also on the card's page, in one go | It waits in Approve, and keeps its place |
| Answer a card whose going live didn't finish | Operator; lead if the answer is already known | Terminal, then GitLab: move it to Ready to try again. The operator also on the card's page | Nothing else goes live. Merging still works |
| Renew the T3 sign-in, every 30 days | Operator | The pages Needs you, from three days before it ends, and Settings: "Renew". Or terminal: `t3rig login --access <level>` | No step can start or finish, though a conversation can go on. The pages and t3rig's own output say so, and after 10 minutes of failed polls the lead is told |
| Resume after a pause | Operator; the lead when told to | Any of t3rig's pages, or terminal: `t3rig resume` | Nothing new starts. Merges still go live |
| Pair a phone or another computer, or remove it | Operator | Terminal: `t3rig pair`, then the code on the device. To remove it: the page Settings | The pages work only on the computer t3rig runs on |
| Change a setting, a role, a workflow or a tag | Operator; the lead when told to | The page Settings | It stays as it is |
| Keep `t3rig run` running | Operator | Terminal | Nothing moves, the pages are down, and no message is sent |
