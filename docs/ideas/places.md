# Places, limits and time

Only a few cards are built at once, one by default. A card keeps its place until it's merged, so what usually decides how fast things
go is how soon you look at a finished one.

```{picture} needs-you
"Needs you" with the part "Holding up other cards" at the top: a merge request that's ready, and a card whose builder asks two questions.
```

## What a place is

"Cards worked on at once" on the page "Settings" is the number of {term}`places <place>`. A card takes one when its builder starts, and gives it back when it's
merged and live, or closed.

- **In Approve, it still has its place.** With one place, no other card is built until you've decided.
- **While its builder waits for your answers, it keeps its place too.** So answer soon.
- **Before the build, it takes one only while an agent works on it.** That's for workflows with a step before the builder.
- **A spec keeps none,** since there's nothing to merge at its end. So specs go on while a merge waits.
- **A card that has a place never waits for one.** After your no, its builder starts at once.

On the board, the first card in Ready says what it waits for.

## Why few can be quicker

It sounds as if three places were three times as fast as one. Often they aren't:

- **Less work is done twice.** With one place, the next card starts from code that has the last one in it. With several, each merge can
  leave the others out of date or in conflict. They then go back to their builders.
- **The computer is shared.** Tests that run at the same time slow each other down, and some fail only because of that. On a strong computer,
  this matters less, and more places can be quicker.
- **Your yes doesn't come sooner.** With three places, three cards wait for you instead of one.

**The other side:** with one place, a merge request or a question that waits holds up every other card that builds. If you look only once a day, one card a day
gets built. Then more places help, best for cards that touch different parts of your project.

Start with one. Add a second when the computer has room, and you see cards wait while nobody needs you.

## What costs usage

Each step is an agent at work on your Claude or Codex account. What uses more:

- **More steps:** `careful` has three, `small` has one.
- **More review rounds,** and each fix after them.
- **A card that comes back** because it was unclear, or because another merge got in its way.
- **A stronger model,** or more effort.

What uses nothing: cards that wait, t3rig's own look at the board, its pages, and a pause.

## When a limit is reached

If Claude's usage limit stops an agent, its card waits in its column, and the agent goes on by itself soon after the limit has reset. Nothing is done
again from the start. A card at any other limit stops in Needs answer.

**In practice:** {doc}`../guide/settings` and {doc}`../guide/needs-you`. **To look something up:** [the queue](../workflow.md#3-the-steps-run) and
[usage limits](../tasks.md#usage-limits).
