# The board is the interface, and work is tasks

**Status:** accepted (2026-12-27); supersedes ADRs 0001 to 0005, 0007 and 0008

t3rig ran OpenRig-style rigs: named, long-lived agents with roles, which passed work to each other.
That needed briefs, pings, handovers and skills installed per seat, and an agent's context lived in
its conversation. t3rig now has no seats. The tracker's board holds the work, a card's column is its
state, and moving a card to Ready is the approval. Each step of a card runs in a fresh thread, and
everything the next step needs is on the card or in its worktree. The OpenRig-compatible specs and
every command for them were removed rather than kept beside the board, because two models of who does
the work doubled the code and the docs.

- **The tracker is replaceable.** `Board` in `src/t3rig/boards.py` is the only code that knows which
  one is in use. GitLab comes first, GitHub works, and Jira is planned, so card ids are text.
- **Behaviour belongs to the task, not its name.** `returns_to` makes a step a check that can send
  work back, and `waits` lets a step pause for other cards.
- **Finished steps are kept** in a history file on the machine that ran them. The board page shows
  it, and later reports can use it.
- **Replies can't drive GitLab.** GitLab runs lines such as `/label ~Ready` in comments as commands,
  so t3rig escapes them. Otherwise an agent's reply could approve work.

**Consequence:** an agent remembers nothing between steps. What isn't on the card or in the worktree
is lost.
