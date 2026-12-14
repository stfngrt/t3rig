<img src="https://raw.githubusercontent.com/stfngrt/t3rig/main/assets/icon.svg" width="64" height="64" alt="">

# t3rig

Run GitLab or GitHub issues as tasks in [T3 Code](https://t3.codes). Each workflow step gets
a fresh agent thread. Implementation and review share an issue worktree. A coordinator is
optional. Existing [OpenRig](https://github.com/mvschwarz/openrig) seat configurations still run.

**Documentation: <https://stfngrt.github.io/t3rig/>**

## Install

Requires [uv](https://docs.astral.sh/uv/) and a running T3 Code with the `t3` CLI.

```sh
git clone https://github.com/stfngrt/t3rig
cd t3rig
uv run t3rig --version
```

Once t3rig is on PyPI, `uv tool install 't3rig[serve]'` will install it as a command instead.

## Board tasks

Copy [the example](examples/tasks/project.yaml) to your project, configure the tracker and
follow the [board setup](docs/tasks.md). With this repository's example you can validate locally:

```sh
uv run t3rig tasks examples/tasks/project.yaml --check
```

With a configured project, run `t3rig tasks tasks.yaml --preview` to inspect the queue and
`t3rig tasks tasks.yaml` to process approved work.

## OpenRig quick start

```sh
uv run t3rig validate examples/two-seat/rig.yaml   # check the spec; starts nothing
uv run t3rig run examples/two-seat/rig.yaml        # start the seats and keep them going
uv run t3rig send examples/two-seat/rig.yaml dev.impl "Hello"   # in another terminal
```

## Docs

- [Getting started](https://stfngrt.github.io/t3rig/getting-started.html)
- [Rig specs](https://stfngrt.github.io/t3rig/rig-specs.html): what's supported, and `rig.t3rig.yaml`
- [Permissions and stopping](https://stfngrt.github.io/t3rig/permissions.html)
- [Pinging the dispatcher](https://stfngrt.github.io/t3rig/watch.html) (`watch`)
- [Status page](https://stfngrt.github.io/t3rig/serve.html) (`serve`)
- [Skills](https://stfngrt.github.io/t3rig/skills.html)
- [Limits](https://stfngrt.github.io/t3rig/limits.html)
- [CLI reference](https://stfngrt.github.io/t3rig/cli.html)
- [Development](https://stfngrt.github.io/t3rig/development.html): checks, the docs build and the
  self rig

## Working on t3rig

`rigs/self` develops t3rig with t3rig. Its seats, and anyone changing the code, should read these
in the repo:

- [`docs/development.md`](https://github.com/stfngrt/t3rig/blob/main/docs/development.md): the checks to run, the docs build, and how the self
  rig works
- [`docs/glossary.md`](https://github.com/stfngrt/t3rig/blob/main/docs/glossary.md): the project's terms
- [`docs/adr/`](https://github.com/stfngrt/t3rig/blob/main/docs/adr/index.md): decisions already made
