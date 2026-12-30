<img src="https://raw.githubusercontent.com/stfngrt/t3rig/main/assets/icon.svg" width="64" height="64" alt="">

# t3rig

You say what you want on a card. Agents in [T3 Code](https://t3.codes) build and check it. You approve the result.

Move an issue on your GitLab or GitHub board to Ready, and t3rig starts an agent for each step of its workflow, posts what they say
on the issue and moves it along. One page shows what needs you, and nothing is merged without your yes.

<a href="https://stfngrt.github.io/t3rig/"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/stfngrt/t3rig/main/docs/_static/pictures/board-dark.png">
  <img src="https://raw.githubusercontent.com/stfngrt/t3rig/main/docs/_static/pictures/board-light.png" alt="The board of a bicycle repair shop's website. Cards are in the columns Ready, In progress, In review, Needs answer and Approve, each with its steps and what it waits for.">
</picture></a>

## The guide

- [What does t3rig do for me?](https://stfngrt.github.io/t3rig/guide/what-it-does.html)
- [How do I start?](https://stfngrt.github.io/t3rig/guide/start.html)
- [How do I tell it what I want?](https://stfngrt.github.io/t3rig/guide/ask.html)
- [What needs me right now?](https://stfngrt.github.io/t3rig/guide/needs-you.html)
- [How do I answer questions?](https://stfngrt.github.io/t3rig/guide/questions.html)
- [How do I check and approve a result?](https://stfngrt.github.io/t3rig/guide/approve.html)
- [What if something goes wrong, or I want it to stop?](https://stfngrt.github.io/t3rig/guide/stop.html)
- [How do I make it faster, cheaper or more careful?](https://stfngrt.github.io/t3rig/guide/settings.html)
- [Can I use it from my phone?](https://stfngrt.github.io/t3rig/guide/phone.html)
- [What are agents allowed to do, and is it safe?](https://stfngrt.github.io/t3rig/guide/safe.html)
- [Where do I find what's finished?](https://stfngrt.github.io/t3rig/guide/finished.html)
- [Can an agent look after all this for me?](https://stfngrt.github.io/t3rig/guide/lead.html)

[How t3rig works](https://stfngrt.github.io/t3rig/ideas/factory.html) explains the ideas behind it, with their reasons.

## Quick start

Requires [uv](https://docs.astral.sh/uv/), a running T3 Code with the `t3` CLI, and a signed-in
[`glab`](https://gitlab.com/gitlab-org/cli).

```sh
uv tool install git+https://github.com/stfngrt/t3rig
cd your-project                        # a checkout that T3 Code has as a project
# copy examples/start.yaml here as tasks.yaml, and set tracker.repo
t3rig login --access auto
t3rig setup                            # creates the board, its columns and labels
t3rig run                              # works Ready cards; live page on http://127.0.0.1:8765/
```

GitHub issues work too. Other trackers and code hosts plug in behind two small contracts; Jira is planned.

`examples/tasks.yaml` is the other example, for looking up more settings.

## Reference

- [Work a board](docs/tasks.md): `tasks.yaml`, and how t3rig behaves in each case
- [From idea to running](docs/workflow.md): a card's path in detail, and how t3rig is developed with t3rig
- [Permissions](docs/permissions.md)
- [Glossary](docs/glossary.md)
- [Development](docs/development.md): checks, the docs build and releasing
