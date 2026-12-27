# The card's description is the spec

**Status:** accepted (2026-12-27)

Steps run in fresh threads, so a builder knows only what's on the card. A rough idea therefore goes
through a `spec` step, whose reply t3rig writes into the description, and a `challenge` step that
reads only that description. A person approves the result by moving the card to Ready, as for any
other work. A comment was the alternative, but it gets buried, and it leaves the builder to work out
which parts of a long discussion still hold.

Borrowed from OpenRig (`docs/reference/product-management-pass.md`, `planning-dial.md`): the test
that the spec alone must be enough for a reader without context, checks written next to each
requirement, more planning only where a wrong plan is costly, and an attack on the plan by someone
who didn't write it. Not borrowed: mission folders, progress and proof files, stages and judging,
because the card and its history already hold those.

- **t3rig keeps the original text**, not the agent, so a person's own words can't be paraphrased away.
- **Ready stays the only approval.** `then` relabels the card and leaves it in Needs answer, rather
  than pausing a run, so the tracker still holds all state.
- **Small work skips this.** `change` is the default workflow.
- **The spec step holds a conversation** (added 2026-12-27, #7). With `talks`, a turn without an
  ending line is a round of questions, posted on the card, and the thread stays open for the
  answers, given in T3 or on the card. Grilling and writing are one step in one thread, because a
  separate writer would only see a summary of what was said. Ready on a card in conversation means
  "here is my answer", not a new attempt, and without a comment it accepts the recommended answers:
  the finished spec still needs the operator's approval, so a slip costs little. Rounds are told
  apart by T3's `runId`, since a turn can start and end between two polls. The method is in the
  task's instructions, not in a skill, because `.claude/skills` isn't in git.
