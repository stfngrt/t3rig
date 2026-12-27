# Glossary

:::{glossary}
board
  The issue board in the tracker, such as a GitLab issue board. It holds all work and its state;
  t3rig keeps no queue of its own.

card
  One issue on the {term}`board`. _Avoid:_ ticket.

state
  Where a card is: ready, running, review, blocked or done. `tracker.states` names the column for
  each. A card in no mapped column is left alone.

task
  A kind of work in `tasks.yaml`, such as `implement`: which agent does it, with what instructions
  and access. _Avoid:_ role, seat.

workflow
  The {term}`tasks <task>` a card goes through, in order.

step
  One {term}`task` of a card's {term}`workflow`, run in its own fresh T3 thread.

check
  A task with `returns_to`: it can send the card back to an earlier step. Cards are in the review
  state while a check runs.

spec
  A card's description once it's complete enough to build from without knowing anything else: intent,
  what to build, settled decisions, how each result is checked, and what isn't included.

round
  One pass through a workflow's checks. Sending work back starts the next round.

attempt
  Everything from a card being taken to it reaching done or blocked. Moving it back to Ready starts
  a new attempt.

worktree
  The card's git worktree on the branch `issue-<id>`, shared by all its steps.

lead
  The T3 thread the operator talks to. It writes and checks cards; the steps do the work.

paper
  The front page on the last 24 hours, with a page for each story. t3rig keeps one for each day.

access level
  The most a task's `mode` may allow, set by `t3rig login`.
:::
