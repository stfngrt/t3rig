# Tasks, not agents

In t3rig you don't keep a team of agents. You describe jobs, and each time a job comes up, a new agent does it, with
everything it needs on the card.

```{picture} workflow
The workflow "careful" in the settings: ready-check, implement, review and try-it, in that order.
```

## Roles and workflows

- **A {term}`role` is a job:** its instructions in plain words, which model does it, and what that may do. `review` is one.
- **A {term}`workflow` is an order of roles.** `change` is ready-check, then implement, then review.
- **A {term}`step` is one role's turn on one card.** For each, t3rig starts an agent in its own T3 thread.

The repair shop's card uses `change`. So three jobs were done for it, by three agents that never talked to each other.

## Each step reads the card

A new agent gets the instructions of its role, your project's `AGENTS.md`, the card's description and comments, and the copy of the code that the
last step left. That's all.

- **What isn't on the card or in the code is lost.** That's why the answers to questions are posted on the card, and why every step writes a report there.
- **You can follow it too.** You read the same as the next agent.
- **Nothing depends on memory.** You can stop t3rig, change a role or switch to another model between two steps.

## What the other way would cost

Agents that stay, each with a role, have to hand work to each other. That needs messages, reminders and handovers, and what an agent knows is
hidden in a conversation that gets longer and longer. t3rig worked like that once, and it was removed.

What it costs this way: each new agent has to read the card and the code first.

## The exception: coming back

If a card comes back to a step, the same agent goes on in its old thread. When the review found that the shop's link still worked after the
appointment, the agent that had built it got the finding. It knows the code already, so it only has to read what's new.

- **That goes for any step,** such as one that writes a spec and gets it back.
- **Except for checks.** Each review starts fresh, so that nobody checks with an opinion from last time.
- **If the old thread is gone,** a new agent gets everything, and the card says so.

After a stop in Needs answer that isn't a question, the card starts over with new agents.

## What you can change

Because a job is only text and a few settings, you can change one without programming: rewrite the instructions, add a role that
checks only your texts, and put it into a workflow. Cards at work keep the steps they started with, so nothing changes under an agent's hands.

**In practice:** {doc}`../guide/settings`. **Next idea:** {doc}`checking`.
