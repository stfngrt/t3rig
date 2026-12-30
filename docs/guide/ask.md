# How do I tell it what I want?

Write it on a card as you'd explain it to someone who has never seen your project, and move the card to Ready. That move
is your yes, so nothing starts before it.

```{picture} card
The page of the card "Let customers cancel an appointment", with its steps and its description: why, in the operator's own words, when it's done and what isn't included.
```

## What a good card says

An agent knows only what's on the card and in the project. What you leave out, it has to ask or guess.

- **Why you want it.** "The phone should ring less" helps an agent decide a hundred small things.
- **Your own words.** Quote yourself. Others compare the result with them later.
- **When it's done,** as things you could see or try yourself.
- **What isn't included,** if someone might add it.

One card should have one useful result. You don't have to know how it's built.

You write cards in GitLab or GitHub, as ordinary issues. t3rig has no button for that. [A lead](lead.md) can write them for you.

## Ready is your yes

On the board page, choose "Ready" in the card's "Move to" list, or drag it there. Moving it in GitLab does the same.

The cards in Ready are the {term}`queue`. They start from the top, so put the most urgent one first in GitLab. The
first one says what it waits for.

## Which workflow for which work

A {term}`workflow` is the list of steps that a card goes through. Before a card starts, choose one in the list on the card, beside
"Move to". Without a choice, it gets the default. The [example for a first project](start.md) has these:

| Workflow | For | What happens |
|---|---|---|
| `small` | Exactly this one thing, and easy to undo | An agent builds it. Nobody reviews it but you |
| `change`, the default | Anything else that's clear | An agent builds it, and asks you first if something important is unclear. Another reviews it |
| `careful` | Work where a mistake would be costly | As `change`, and a third agent tries the result |
| `spec` | A rough idea | An agent asks until it's clear and writes it down. You approve that before anyone builds |

If you're in doubt, take the default.

## Start from a rough idea

1. Write down what you have, even if it's one sentence, choose `spec`, and move the card to Ready.
2. Answer the questions. They [come one by one](questions.md).
3. The card stops in Needs answer with a {term}`spec`: the full description, with your own text kept below it. Read it on the card's page.
4. Press "Approve this spec", and the build starts.

If the spec isn't right, comment on the card in GitLab, change its label back to `workflow::spec`, and move it to Ready.

**Why it works this way:** {doc}`../ideas/cards` and {doc}`../ideas/checking`.
