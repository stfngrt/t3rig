---
description: Work a GitLab or GitHub issue board with T3 Code agents, one thread for each step of a card.
---

# t3rig

```{raw} html
<div class="hero">
  <img src="_static/icon.svg" alt="">
  <h1>t3rig</h1>
  <p class="tagline">You say what you want on a card. Agents build and check it. You approve the result.</p>
</div>
```

```{button-ref} guide/start
:ref-type: doc
:color: primary
:class: sd-mr-2
Get started
```

```{button-link} https://github.com/stfngrt/t3rig
:outline:
:color: primary
View on GitHub
```

```{picture} board
The board of a bicycle repair shop's website. Cards are in the columns Ready, In progress, In review, Needs answer and Approve, each with its steps and what it waits for.
```

t3rig works the issue board of your project in GitLab or GitHub. Move a {term}`card` to Ready, and agents in
[T3 Code](https://t3.codes) build it, one after the other. You see on one page what needs you, and nothing is merged
without your yes.

## The guide

- [What does t3rig do for me?](guide/what-it-does.md)
- [How do I start?](guide/start.md)
- [How do I tell it what I want?](guide/ask.md)
- [What needs me right now?](guide/needs-you.md)
- [How do I answer questions?](guide/questions.md)
- [How do I check and approve a result?](guide/approve.md)
- [What if something goes wrong, or I want it to stop?](guide/stop.md)
- [How do I make it faster, cheaper or more careful?](guide/settings.md)
- [Can I use it from my phone?](guide/phone.md)
- [What are agents allowed to do, and is it safe?](guide/safe.md)
- [Where do I find what's finished?](guide/finished.md)
- [Can an agent look after all this for me?](guide/lead.md)

## How t3rig works

The ideas behind it, with their reasons. Read them in this order, and you can tell yourself what t3rig will do.

- [The factory](ideas/factory.md): who decides, who works, and who only passes things on
- [Cards, columns and Ready](ideas/cards.md): what happens to a card after your yes
- [Tasks, not agents](ideas/tasks.md): why each step starts fresh
- [Building and checking are apart](ideas/checking.md): who looks at the work, and how often
- [The lead and the operator](ideas/lead.md): who answers what, and what needs your yes
- [Safe by the way it's built](ideas/safety.md): copies, the merge, going live, and what isn't protected
- [Places, limits and time](ideas/places.md): what makes it fast or slow, and what costs usage

```{toctree}
:hidden:
:caption: Guide

guide/what-it-does
guide/start
guide/ask
guide/needs-you
guide/questions
guide/approve
guide/stop
guide/settings
guide/phone
guide/safe
guide/finished
guide/lead
```

```{toctree}
:hidden:
:caption: How t3rig works

ideas/factory
ideas/cards
ideas/tasks
ideas/checking
ideas/lead
ideas/safety
ideas/places
```

```{toctree}
:hidden:
:caption: Reference

tasks
workflow
permissions
cli
glossary
```

```{toctree}
:hidden:
:caption: Project

development
```
