# Building and checking are apart

Whoever builds something doesn't judge it. Another agent looks at it with fresh eyes, and how many do depends on what a mistake would
cost.

```{picture} approve
The repair shop's card in Approve. Its steps say: implement done, review sent the card back, implement in round 2 done.
```

## Why somebody else looks

Nobody here checks their own work. A reviewer starts from the card and your words, without knowing what the builder was thinking. In
the example, the builder tested that the link cancels an appointment. The reviewer asked what the link does a week later.

A {term}`check` doesn't repair anything: it sends the card back with what it found. The builder repairs it, because it knows the code already.

## Two kinds of checks

- **A review reads.** It compares the change with the card: what's missing, wrong, untested, or not asked for.
- **A try-out uses.** It does what you'd do: opens the page, clicks the link, enters nonsense. It finds what looks right in the code and
  still doesn't work, which a review can miss.

A try-out takes longer. So only the workflow `careful` has one.

Besides these, GitLab or GitHub can run your project's own tests on each merge request. That doesn't depend on what an
agent says.

## How often they look

With "Review rounds" at 1, as in [the example](../guide/start.md), each check looks once. What it finds is fixed, and the card goes on. Another look costs
time and usage for each card. In return, t3rig tells you "Not checked again", so that you compare the fix yourself.

With 2 or more, the check looks again after a fix. With 0, nobody looks before you, and you're told "Nobody reviewed this".

A check that has used up its looks never holds up a card. The last word is yours.

## How to choose a workflow

Two questions decide it:

1. **How unclear is it?** That decides whether it needs a spec before the build.
2. **What would a mistake cost?** That decides how much happens after it.

| | A mistake is easy to undo | A mistake would be costly |
|---|---|---|
| **Exactly clear** | `small`: only build it | `careful` |
| **Clear, with small gaps** | `change`: build, with questions if needed, and review | `careful`: also try it |
| **A rough idea** | `spec`, then `change` | `spec`, then `careful` |

After a spec, the example goes on with `change`. For the last case, change the card's label to `workflow::careful` before you approve
the spec.

If every card were `careful`, a corrected phone number would wait for a try-out. If every card were `small`, you'd be the only one who looks, at the merge.

**In practice:** {doc}`../guide/ask` and {doc}`../guide/approve`. **Next idea:** {doc}`lead`.
