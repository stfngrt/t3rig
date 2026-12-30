# What are agents allowed to do, and is it safe?

Agents work on their own copy of your code, and they're told not to merge or approve. But that's a rule, not a wall: an agent
that may run commands could do whatever you can do on that computer.

```{picture} role
The page of the role "review" in the settings, with its instructions, its model and the setting "May do", which is "auto".
```

## What they're told

Each agent is told that it may commit, push its card's own branch and open its merge request. It's told not to merge, approve,
close cards or push anywhere else.

## What you can set

"May do" on a role's page in "Settings" says how much an agent does without asking:

| May do | What it means |
|---|---|
| `approval-required` | It asks you in T3 before anything that changes something |
| `auto-accept-edits` | It edits files by itself, and may ask before other commands |
| `auto` | It works on its own, with T3's own checks |
| `full-access` | It runs anything, without a check |

With a lower "May do", you're asked more often, and the card waits until you've answered in T3.

**Your sign-in is the upper limit,** here `t3rig login --access auto`. A role above it can't start. In the example file, every role is `auto`, so
to sign in lower, first lower "May do" for each role.

## What protects you

- **Nothing starts without Ready,** and nothing is taken over without a merge.
- **Each card has a copy of the code to itself.** Mistakes stay there until you merge.
- **Only comments from people with access to your project** reach agents.

## What doesn't

- **Agents use your accounts.** They could merge or approve with them, even though they're told not to.
- **t3rig can't prove who answered.** An agent that runs commands could use t3rig's pages as you.
- **After each merge, your go-live command runs** under your account.

## What you should do

1. **Protect your main branch** on GitLab or GitHub, and require passed tests before a merge.
2. **Use a computer** where an agent's mistake wouldn't be a disaster, and have a backup.
3. **On a public project, read a stranger's card** before you move it to Ready. Its text goes to the agents.
4. **Choose `full-access` only** if you'd let the agent do anything there.

**All of it, in detail:** {doc}`../permissions`. **Why it's built this way:** {doc}`../ideas/safety`.
