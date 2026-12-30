# What does t3rig do for me?

t3rig takes a task that you described, lets agents build and check it, and brings you the result to
approve. You say what you want and decide at the end. What's in between happens without you.

```{raw} html
:file: ../drawings/way.html
```

You write what you want on a {term}`card`, which is an issue on your project's {term}`board` in GitLab or
GitHub. When you move it to Ready, t3rig starts an agent in [T3 Code](https://t3.codes) for each {term}`step` of
the work, posts what they say on the card, and moves the card along the board.

## An example

A bicycle repair shop wants customers to cancel appointments online. The guide follows this card all the way:

1. You write the card "Let customers cancel an appointment" and move it to Ready.
2. An agent reads it and asks how late people may cancel. You pick "Until the evening before".
3. The same agent builds it, runs the tests and opens a {term}`merge request`: the change, ready to be looked at and
   taken over.
4. Another one reviews it and finds that the link still works after the appointment. The builder fixes that.
5. You look at the result and merge it. t3rig brings it into use and closes the card.

## What it takes off your hands

- Starting agents, one after the other, with everything they need to know.
- Passing on what the review found, and your answers.
- Keeping a finished change up to date while it waits for you.
- Bringing it into use after your yes, and cleaning up.
- Telling you what needs you, and in a daily paper what happened.

## What stays yours

- **What gets built.** Nothing starts until its card is in Ready.
- **The questions only you can answer,** such as about money or taste.
- **Whether the result is good.** t3rig never merges anything.

You can hand part of this to [a lead](lead.md), an agent that you talk to and that looks after the board for you.

## What you need for it

A project in GitLab or GitHub, and T3 Code with Claude or Codex. The agents work with your Claude or
Codex account, so what they do counts towards its limits. [How do I start?](start.md) goes through it.

**Why it works this way:** {doc}`../ideas/factory` shows everything that takes part, on one page.
