# What if something goes wrong, or I want it to stop?

Press "Pause" on the board page. Agents finish the step they're at, and nothing new starts until you press "Resume". To stop
only one card, move it out of its column or close it.

```{picture} paused
The board page while t3rig is paused. It says since when, that nothing new starts until it's resumed, and which cards' agents are still finishing. Beside that is the button "Resume".
```

## Stop everything for a while

- **Pause** with the button, or with `t3rig pause` in the project's folder. A pause never ends by itself, not even when you restart.
- **While it's paused,** you can still answer, move cards and merge. Merges still go live. Everything else waits.
- **Resume** with the button on any page, or with `t3rig resume`. Work goes on from the board as it is then.

[What a pause does to each kind of work](../tasks.md#pausing) is in the reference.

## Stop one card

Move it to another column, or close it in GitLab or GitHub. t3rig then stops its agent. What the agent has done so far stays in the
card's own copy of the code. Moving the card to Ready again starts its steps from the beginning, in that same copy.

## A card stopped

A card in Needs answer can't go on by itself. "Needs you" and the card's page say why.

1. **Read the reason,** such as an agent that's missing something, or a run that failed.
2. **Settle it.** Write your answer in the box and press "Send answer". t3rig posts it on the card and moves the card to Ready.
3. **If it stops twice for the same reason,** the card is probably unclear. [Improve its description](ask.md) instead of trying again.

## A card seems to hang

- **It's in Ready and doesn't start.** The card says what it waits for: usually for you to merge another one, or to answer its questions.
- **It says when it goes on.** Claude's usage limit is reached. t3rig carries on by itself after that.
- **It's been in progress for long.** Open its thread, which is linked on the card, and see what the agent is doing. You can write to it there.
- **An agent waits for a permission.** "Needs you" says "Its agent asks something in T3". Only you can give it, there.
- **It's in two columns.** That happens when a label was added by hand. Remove one of them in GitLab or GitHub.
- **Nothing moves at all.** The board page shows an error if t3rig can't reach GitLab, GitHub or T3. If the page doesn't open, start `t3rig run` again.

## Go back

**Before the merge,** nothing has changed for anyone: say no, or close the card. **After it,** t3rig doesn't undo anything by itself. Revert
the merge request on GitLab or GitHub, or write a card for it.

**To look something up:** [why a card stops](../workflow.md#how-a-card-stops).
**Why it works this way:** {doc}`../ideas/safety`.
