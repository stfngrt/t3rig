# What needs me right now?

Open "Needs you". It lists everything that waits for you, with the most urgent first. If it's empty, you have nothing to do.

```{picture} needs-you
The page "Needs you". Under "Holding up other cards" are a merge request that's ready and a card whose builder asks two questions, each with choices.
```

The number beside "Needs you" in the menu is there on every page, so a glance is enough.

## What can be there

| It says | What to do |
|---|---|
| Its agent asks you 2 questions | [Pick an answer](questions.md) for each |
| Ready for you | [Look at the result](approve.md), then merge it or send it back |
| Open comments, or Refused | GitLab or GitHub doesn't allow the merge yet. The entry says why |
| Its spec is ready | [Read it and approve it](ask.md#start-from-a-rough-idea) on the card's page |
| Waiting for your answer | The card stopped. [Read why, and answer](stop.md#a-card-stopped) |
| Its agent asks something in T3 | Open its thread, and allow or refuse what it wants to do |
| The lead asks you | [Answer it](lead.md) like any other question |
| T3 sign-in ends, with a date | Press "Renew", and it lasts another 30 days |

## What comes first

**"Holding up other cards"** is at the top. A card keeps its {term}`place` from when its builder starts until you've merged it, also while the builder
waits for your answers, and only a few cards have one at a time. So one answer there can set others going.

Below come the others, with the longest wait first. At the very end are entries that only have to wait themselves, such as for
tests that are running. They don't count in the number.

## What you can safely ignore

- **Cards in Ready, In progress and In review.** They move by themselves.
- **"With the lead":** questions that [your lead](lead.md) is looking at. What it can't answer comes up to you by itself.
- **A merge request that's out of date or in conflict.** It goes back to its builder by itself. If that doesn't help, the card
  comes back here.
- **A usage limit.** The card says when it goes on.

If you wait, nothing breaks. Cards stay where they are until you're back. Only new work may have to wait for a free place.

## The board

The page "Board" shows all cards in their columns. A coloured edge marks those that need you. Use it to move cards and to see
the order of what's next. To catch up after a day away, [the paper](finished.md) is quicker.

**To look something up:** [the pages](../tasks.md#the-pages) and [the states of a merge request](../tasks.md#merge-request-states).
**Why it works this way:** {doc}`../ideas/places`.
