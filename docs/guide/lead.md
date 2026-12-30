# Can an agent look after all this for me?

Yes. A {term}`lead` is one T3 thread that you talk to. It writes your cards, answers the agents' questions first, and brings you
only what needs you. You can do without one.

```{raw} html
:file: ../drawings/answers.html
```

## What changes with a lead

| | Without a lead | With a lead |
|---|---|---|
| Cards | You write them | You say what you want, and it writes them |
| Questions | All come to you | It answers what's already settled. The rest comes to you |
| Results | You look for them | It hears of each, can check it first and asks you |
| Trouble | You see it on the pages | t3rig tells it, and it tells you |

## Get one

1. **Write down what it may do,** in a file in your project. t3rig doesn't set any limits here: they're your instructions. You can start from
   [the ones that t3rig's own lead has](https://github.com/stfngrt/t3rig/blob/main/docs/agents/lead.md).
2. **Start a thread in T3** in your project, and tell it to read that file.
3. **Let it run** `t3rig lead` in the project's folder. From then on, t3rig sends messages to this thread.

To hand over to a new thread, run the same command there.

To let t3rig wake the lead when nothing has happened for a while, fill in "Wake the lead after this many quiet minutes" on the page
"Settings", such as with 30.

## When it asks you something

Its questions are on "Needs you", marked "From the lead", or at the card they're about. They look like an agent's, with choices.

**Your answer is a yes to exactly what the question says,** such as "May I merge this?". So read these more closely than others. You can only answer
them on t3rig's pages.

## When you disagree

What it answered in your place in the last 7 days is under "Answered for you" on "Needs you". Older answers are on each card's page. [Press "I see it differently"](questions.md#what-the-lead-answered-for-you)
to correct it.

**To look something up:** [when the lead gets a message](../tasks.md#a-lead) and [its commands](../tasks.md#lead-commands).
**Why it works this way:** {doc}`../ideas/lead`.
