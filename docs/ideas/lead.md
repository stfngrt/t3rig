# The lead and the operator

You're the {term}`operator`: what gets built and what's taken over is your decision. A {term}`lead` is an agent that takes the rest off you, and
brings you only what nobody else can answer.

```{raw} html
:file: ../drawings/answers.html
```

## Who answers what

The repair shop's agent asked three questions:

| Question | Who answered | Why |
|---|---|---|
| How late can a customer still cancel? | You | It changes what your customers get |
| What happens to a deposit? | You | It's about money |
| Does the page say "Cancel" or "Call off"? | The lead | The shop's own notes on wording settle it |

The lead answers what the code, the docs or your own words settle, and details that are easy to change later. What's hard to undo, costs
something, or concerns security goes to you. That's the rule in the [instructions of t3rig's own lead](https://github.com/stfngrt/t3rig/blob/main/docs/agents/lead.md).
You write your own.

## How a question travels

1. The agent ends its turn with questions, each with a recommendation. t3rig puts them on the card.
2. The lead gets them first. It has 15 minutes. What's left then goes to you, so nothing is stuck with an agent that doesn't react.
3. Without a lead, all of them go to you at once.
4. When the last one is answered, t3rig posts who answered what, and the same agent goes on.

## Why the lead goes first

Without it, you'd be asked things that your own project already answers. And the questions that do need you would be lost among
them.

The risk is that it answers something you'd have decided differently. That's why its answers always carry its name and its reason, never yours, why
"Needs you" lists those of the last 7 days, and why you can object to any of them on its card's page, even afterwards.

## What needs your yes

Four things shouldn't happen without you. t3rig's own lead has this rule, and it's a good start for yours:

- **Start new work,** by moving a card to Ready or saying so to the lead.
- **Merge,** or tell the lead to, each time.
- **Publish** something.
- **Allow agents more** than before.

The lead can carry them out, but the yes has to be yours.

:::{important}
This is a rule for your lead's instructions, and not a lock. t3rig enforces only a part: it never merges, and a lead's answer by command always counts as the
lead's. Anyone who can change labels on your board can move a card to Ready. {doc}`safety` says what really holds.
:::

## Why one lasting thread

Every other agent ends with its step. The lead stays, because it keeps the work moving across all cards, and you talk to it. Still, the board is
the memory: what matters is on the cards. So a new thread can take over at any time.

**In practice:** {doc}`../guide/lead` and {doc}`../guide/questions`. **Next idea:** {doc}`safety`.
