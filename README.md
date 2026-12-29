<img src="https://raw.githubusercontent.com/stfngrt/t3rig/main/assets/icon.svg" width="64" height="64" alt="">

# t3rig

Your issue board, worked by agents in [T3 Code](https://t3.codes). Move a GitLab issue to Ready, and
t3rig runs each step of its workflow (say, implement then review) in a thread of its own, posts the
results on the issue and moves the card along. What a review finds goes back to the thread that built
it. You define tasks, not agents.

A project can let the agents open the merge requests too, on GitLab or GitHub, also if its board is on
the other one. They run its tests first, its
pipeline checks again, and merging is your yes. Then t3rig runs the project's command to go live.

You can use its pages from your phone too, once you've paired it.

A daily paper tells you in one short read what happened, what's stuck and what needs you.

## Quick start

Requires [uv](https://docs.astral.sh/uv/), a running T3 Code with the `t3` CLI, and a signed-in
[`glab`](https://gitlab.com/gitlab-org/cli).

```sh
uv tool install git+https://github.com/stfngrt/t3rig
cd your-project                        # a checkout that T3 Code has as a project
# copy examples/tasks.yaml here as tasks.yaml, and set tracker.repo
t3rig login --access auto-accept-edits
t3rig setup                            # creates the board, its columns and labels
t3rig run                              # works Ready cards; live page on http://127.0.0.1:8765/
```

GitHub issues work too. Other trackers and code hosts plug in behind two small contracts; Jira is planned.

## Docs

- [Work a board](docs/tasks.md): setup, `tasks.yaml`, and how steps end
- [From idea to running](docs/workflow.md): a card's whole path, and where a person has to act
- [Permissions](docs/permissions.md)
- [Glossary](docs/glossary.md)
- [Development](docs/development.md): checks, the docs build and releasing
