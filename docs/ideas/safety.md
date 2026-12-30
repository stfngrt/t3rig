# Safe by the way it's built

An agent's mistake should cost you a look, not your work. So each card is built in a copy, nothing counts until you merge it, and
t3rig stops rather than guess. But it isn't a lock against an agent that breaks its rules.

```{picture} merge-requests
The page "Merge requests": the repair shop's change is ready to be merged, and three earlier ones are running.
```

## A copy for each card

Each card gets a {term}`worktree`, which is a copy of your code in a folder of its own, and a branch such as `issue-12`. All the card's steps work
there.

- **Your own folder stays as it is,** and so does everyone else's work.
- **Two cards can be built at once** without seeing each other's half-finished changes.
- **A failed attempt leaves nothing behind** in your code.

The other way is there too: with `worktrees: false`, agents work in your own folder. Then only one card can be worked on at a time.

## The merge is the yes

You approve in GitLab or GitHub, by merging. t3rig never merges, and has no button for it. There, the change itself, what shows that it works, the tests and every comment
are in one place, and the host can refuse a merge whose tests failed.

"No" is just as simple: the same builder gets your comments and changes the same merge request.

## Going live

After the merge, t3rig brings your {term}`main folder` up to date and runs the command that you gave it. Then it may run a second one, which says whether it worked.

- **One card at a time,** in the order of the merges.
- **If it fails, everything after it waits.** The card goes to Needs answer. The change stays merged: undoing it is ordinary work, with a card of its own.
- **If your folder has changes, t3rig stops** before it touches them.
- **If t3rig itself is stopped halfway,** it doesn't run the command a second time by itself.

t3rig doesn't bring back the version from before. Only a project that is t3rig itself has that: there, a new version that doesn't start is replaced by
the last one. For your project, let your own command do it, or revert the merge.

## What isn't protected

- **Rules are words.** Agents are told not to merge or approve. They use your accounts, so nothing in t3rig could stop them.
- **There's no wall around an agent.** One that may run commands can reach what you can reach on that computer.
- **t3rig believes who answers.** It can't prove that it was you.
- **Whoever holds a paired phone** can approve work with it.

What does hold is outside t3rig: a main branch that's protected on GitLab or GitHub and takes only merges with passed tests, and a computer
where little can go wrong.

**In practice:** {doc}`../guide/safe` and {doc}`../guide/approve`. **All limits in detail:** {doc}`../permissions`.
**Next idea:** {doc}`places`.
