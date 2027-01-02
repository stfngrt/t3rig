# Glossary

:::{glossary}
tracker
  The service that holds the cards, such as GitLab or GitHub: `tracker` in `tasks.yaml`.

code host
  The service that holds the code and its {term}`merge requests <merge request>`: `code` in `tasks.yaml`,
  or else the {term}`tracker`, if that hosts code too.

board
  The issue board in the {term}`tracker`, such as a GitLab issue board. It holds all work and its state;
  t3rig keeps no queue of its own.

card
  One issue on the {term}`board`. _Avoid:_ ticket.

finished card
  A {term}`card` that's done, closed or off the {term}`board`. t3rig keeps a copy of it for the page "Done",
  only to read. _Avoid:_ archived card: the page "Archive" has the {term}`papers <paper>`.

state
  Where a card is: ready, running, review, blocked, approve or done. `tracker.states` names the
  column for each. Approve exists only with `merge_requests`. A card in no mapped column is left
  alone, and so is one with the labels of several, until one is left.

role
  A kind of work, such as `implement`: which agent does it, with what instructions and access. In
  `tasks.yaml` it's an entry under `tasks`, and the label `task::<name>` gives a card this one role. _Avoid:_ seat.

task
  A {term}`role`, by the name it has in `tasks.yaml`. The pages say role.

workflow
  The {term}`roles <role>` a card goes through, in order.

tag
  A card's label `workflow::<name>` or `task::<name>`, which chooses its {term}`workflow` or its one {term}`role`.

level
  How much planning and checking a card gets, by how unclear and how risky it is. In this repository
  the {term}`lead` picks it and sets it as the card's `workflow::` label: small, change or
  spec. _Avoid:_ size. Not the {term}`access level`.

step
  One {term}`role`'s turn in a card's {term}`workflow`, run in its own T3 thread. Once the step has ended, its
  thread is settled. If the card comes back to the step, it goes on in that thread, except for a
  {term}`check`: that always gets a fresh one.

check
  A {term}`role` with `returns_to`: it can send the card back to an earlier step. Cards are in the review
  state while a check runs. `reviews` in the workflow says how often each one may look at a card: with 0
  none runs, with 1 its findings are fixed and not looked at again.

spec
  A card's description once it's complete enough to build from without knowing anything else: intent,
  what to build, settled decisions, how each result is checked, and what isn't included.

round
  One pass through a workflow's steps, from the {term}`builder` on. Each time a {term}`check` sends work back, the
  next round starts. "Review rounds" on the Settings page is `reviews`: how often each check may look.

question round
  A turn of a `talks` step that ends with questions instead of an ending line. t3rig posts it on
  the card, which waits in Needs answer with its thread open until every question is answered. Each question
  is either with the {term}`lead`, which has it first, or with the operator, after the lead passed it on or
  didn't deal with it in time. The lead can ask the operator a round of its own, which holds up no card.
  _Avoid:_ round, alone.

decision
  What the operator decided, or what the {term}`lead` answered for them, with a number that stays, such as D12. t3rig records
  what happens on its pages by itself, and the lead writes down what's decided in T3. A later one can replace it.

conversation
  A `talks` step's thread across its question rounds, from its first prompt to its ending line.

attempt
  Everything from a card being taken to it reaching done or blocked. Moving it back to Ready starts
  a new attempt, except for a card in a conversation, where Ready passes on the comments as the answer.

worktree
  The card's git worktree on the branch `issue-<id>`, shared by all its steps.

builder
  The step that builds a card's change: the one its workflow's last {term}`check` returns to, or the
  first step that doesn't wait (`waits`) if there's no check, but never a check itself. A no at the merge request, or a merge request that can't be merged,
  sends the card back to it, in the same thread.

merge request
  With `merge_requests: true`, where finished work waits for the operator, in Approve. Merging it is
  the approval. t3rig's word for both hosts: on GitHub, it's a pull request. It's where the code is,
  which `code` in `tasks.yaml` can put on another host than the {term}`board`. The page "Merge requests"
  shows what [state](tasks.md#merge-request-states) each is in, such as ready for you or out of date. That's
  the host's answer, not the card's {term}`state`. _Avoid:_ pull request, except for GitHub's own.

main folder
  The project's own checkout, where `tasks.yaml` is and `t3rig run` runs. Cards are built in
  {term}`worktrees <worktree>` beside it.

go live
  After a merge, bring the {term}`main folder` up to date and run the project's `go_live` command
  there. _Avoid:_ deploy.

operator
  The person whose project it is. They say what they want, answer what nobody else can, and approve what's
  started and what's merged. The guide says "you". _Avoid:_ user.

lead
  The T3 thread the {term}`operator` talks to, and the project's one lasting thread. It writes and checks
  cards and answers the steps' questions first; cards and their threads do the work.

place
  One of the `max_parallel` cards that may be worked at once. With `merge_requests`, a card keeps its
  place from when its {term}`builder` starts until it's merged and live, closed or withdrawn. A card
  that builds nothing to merge, such as a {term}`spec`, needs none: it starts when fewer agents are at
  work than there are places.

queue
  The approved cards in Ready, taken in their order on the {term}`board`, or the oldest first where the columns are
  GitHub labels. One that builds nothing to
  merge can go past cards that wait for a {term}`place`.

planning thread
  A T3 thread that settles one topic with the operator and hands the result to the {term}`lead`. It
  creates no cards and changes no code. Not the `plan` {term}`step`, which works on a card.

pause
  From "Pause" or `t3rig pause` until someone resumes, t3rig starts nothing new. Agents that are working
  finish their {term}`step`, and merges still {term}`go live`. Not a `waits` task, which waits for other
  cards.

paper
  The operator's short read on the last 24 hours: what happened, what's stuck and what needs them. A
  front page, with a page for each story. It looks back, while the {term}`board` shows the present.
  t3rig keeps one for each day.

paired device
  A phone or another computer that may use t3rig's pages over the network, after someone entered a code from
  `t3rig pair` on it once. _Avoid:_ user, account: whoever holds it can do everything the pages can.

access level
  The most a task's `mode` may allow, set by `t3rig login`.
:::
