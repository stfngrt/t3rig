# How the agents work together

## Who does what

| Who | Does | Doesn't |
|---|---|---|
| Operator | Says what's wanted, approves specs and merges | |
| Lead | Creates cards, moves them to Ready, checks results, merges when the operator says so. Makes simple changes the operator asked for straight on `main`, as `lead.md` describes | Write any other code, open merge requests or go live |
| Planning thread | Settles one topic with the operator and records it on its ticket | Create cards, move them to Ready, or change code |
| Steps (builder, reviewer) | Work on one card. The builder runs the tests, commits and opens the merge request; the reviewer checks it | Approve or merge |
| t3rig | Starts the steps for Ready cards, tells the lead when a card stops, and goes live after the merge | Decide what gets built |

## Handing over from planning

1. The planning thread writes the decisions on the ticket, with the text for the cards.
2. It asks the operator whether the plan is approved, and records the answer there.
3. It messages the lead with the link and what was approved.
4. The lead creates the cards, moves the approved ones to Ready, and tells the operator what it started.

A decision changes the page it's about. Its reason stays on the card and its merge request.

If the operator asks a thread for something that's another's job, it says so and passes it on.
