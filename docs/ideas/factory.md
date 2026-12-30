# The factory

You decide, agents work, and t3rig only passes things on between them. Everything about a piece of work is on its
card or in its branch, so you can look at it, stop it or take it over at any moment.

```{raw} html
:file: ../drawings/factory.html
```

## Who does what

| | Its part | What it never does |
|---|---|---|
| **You,** the {term}`operator` | Say what you want, answer, and approve the result | |
| **The {term}`lead`,** if you want one | Writes cards, answers what's already settled, asks you the rest | Anything your instructions to it don't allow |
| **The {term}`board`** | Holds the cards. A card's column says where it is | |
| **t3rig** | Reads the board, starts the agents, posts their replies, moves the cards | Decides what gets built, writes code, or merges |
| **The agents** | Each does one {term}`step` for one card | Merge or approve, by the rules they're told |
| **The repository** | Holds the code, a branch for each card, and the {term}`merge requests <merge request>` | |

The blue arrows are the two decisions: what starts, and what's taken over. They're yours, also when a lead carries them out for you.

## Follow one card

The bicycle repair shop's card, "Let customers cancel an appointment", touches every part:

1. **You move it to Ready.** On the board, it now has the label of that column.
2. **t3rig sees it** the next time it looks, which it does every 30 seconds. It makes a copy of the code for the card and starts an agent in it.
3. **The agent asks** how late customers can cancel. t3rig puts the question on the card and on "Needs you". You answer.
4. **The same agent builds it** on the card's own branch, and opens a merge request.
5. **Another one reviews it,** and t3rig hands what it found to the builder, which fixes it.
6. **You merge.** t3rig notices, runs the shop's command that updates the website, and closes the card.

## Why t3rig decides nothing

t3rig follows the columns and the last line of each agent's reply, such as `T3RIG DONE`. It doesn't judge whether work is good.
It can't fix anything either, so it runs no tests: the builder runs them, because it can fix what fails and try again. GitLab or
GitHub can run them once more on the merge request, as the check that doesn't depend on any agent.

## What that means for you

- **The board is an ordinary issue board** in GitLab or GitHub. You can use it there as always, also while t3rig is stopped.
- **The agents run in T3 Code,** so you can open each one's thread, read along and write to it.
- **The code stays in your repository.** What t3rig produces is a normal merge request.

**In practice:** {doc}`../guide/what-it-does`. **Next idea:** {doc}`cards`.
