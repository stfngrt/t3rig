# The pages can change the board

**Status:** accepted (2026-12-27)

[ADR 0010](0010-the-board-is-the-interface.md) made the tracker's board the interface, and t3rig's
own page a read-only view of it. The operator asked to work the whole board
from that page, with drag and drop.

- **The tracker still holds all state.** A move on the page is written to the tracker at once, and
  t3rig acts on it at the next poll as if it had been made there. Nothing is kept beside it.
- **Only this machine can change anything.** The pages have no login, and moving a card to Ready
  approves work. With `--host` on another address they stay read-only. Changes also need a header
  that another website's page can't send, and the Host check from before still applies.
- **t3rig alone fills In progress and In review,** since a card there without a run would mean nothing.
- **Not on the page:** creating, ordering, editing and commenting on cards. The tracker does that.
