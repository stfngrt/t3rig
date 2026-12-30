# How the agents work together

Cards and their threads do the work: one for each step. The lead is the one lasting thread.
This is how information travels. The thick arrow is how the lead hears what needs it.

```mermaid
flowchart TD
    Operator -->|wishes, yes or no| Lead
    Lead -->|what it did, and links| Operator
    t3rig ==>|what needs it, with a link| Lead
    Lead -->|writes it, moves it to Ready| Card
    Operator -->|comments, or moves it to Ready| Card
    t3rig <-->|reads the column, posts replies| Card
    t3rig <-->|card and instructions out, reply back| Agents
    Lead -->|answers questions first, or passes them on, and asks its own, by command| t3rig
    Operator -->|answers the rest and the lead on Needs you| t3rig
    Operator -->|permissions, in T3| Agents
    Agents -->|builder opens it| MR[Merge request]
    Operator -->|merges or comments| MR
    Lead -->|reads it, merges it or sends it back| MR
    t3rig <-->|reads state and comments, goes live after the merge| MR
    linkStyle 2 stroke:#e8590c,stroke-width:5px
```

## Who does what

| Who | Does | Doesn't |
|---|---|---|
| Operator | Says what's wanted, approves specs, answers what the lead can't and what it asks. Decides on merges that could lose data or change what agents may do | |
| Lead | Creates cards, picks their level, moves approved ones to Ready, answers the steps' questions first and passes the rest on to the operator, checks results and merges them, or asks first where `lead.md` says so. Makes simple changes the operator asked for in small pull requests that it merges itself, as `lead.md` describes | Write any other code, open other merge requests or go live |
| Planning thread | Settles one topic with the operator and records it on its ticket | Create cards, move them to Ready, or change code |
| Steps (builder, reviewer) | Work on one card. The builder asks the lead when it has a real question, runs the tests, commits and opens the merge request; the reviewer checks it once | Approve, merge, or write in other steps' threads |
| t3rig | Starts the steps for Ready cards in their order, wakes the lead when something changed or an agent works for long, and goes live after the merge | Decide what gets built |

## Handing over from planning

1. The planning thread writes the decisions on the ticket, with the text for the cards.
2. It asks the operator whether the plan is approved, and records the answer there.
3. It messages the lead with the link and what was approved.
4. The lead creates the cards, moves the approved ones to Ready, and tells the operator what it started.

A decision changes the page it's about. Its reason stays on the card and its merge request.

If the operator asks a thread for something that's another's job, it says so and passes it on.
