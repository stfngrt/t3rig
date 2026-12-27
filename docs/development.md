# Development

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv run t3rig --version
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run sphinx-build -W -b html docs docs/_build/html
```

Whoever builds a card runs all of these, and fixes and repeats until they pass, before opening the
merge request. GitHub then runs them again as the independent check, in `.github/workflows/ci.yml`, as
`lint`, `format`, `test` and `docs`. A merge request can't be merged until all four have passed. The
merge rules on GitHub refer to those names, so change them only together.

## Building these docs

The docs dependencies are in the `docs` dependency group, which `uv run` installs by default.

```sh
uv run sphinx-build -W -b html docs docs/_build/html
```

Warnings fail the build. The CLI reference is generated from `t3rig.cli.build_parser`, so it needs
no manual updates. On every push to `main`, once the checks have passed, the job `pages` in
`ci.yml` publishes the site to GitHub Pages (<https://stfngrt.github.io/t3rig/>).

## Releasing

t3rig is published to PyPI as [`t3rig`](https://pypi.org/p/t3rig) by
`.github/workflows/release.yml`, with [trusted
publishing](https://docs.pypi.org/trusted-publishers/): no token is stored anywhere. Pushing
a version's tag starts it.

1. In the release merge request, set `version` in `pyproject.toml` to the new `X.Y.Z`, and move the
   "Unreleased" entries in `CHANGELOG.md` under a heading for that version.

   For the **first** release only, make `uv tool install t3rig` the install step in `README.md`, and
   drop "(not yet released)" from the version's heading in `CHANGELOG.md`.
2. After it's merged, tag the commit on `main` and push the tag:

   ```sh
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

   The workflow runs the checks (ruff, pytest and the `-W` docs build), fails if the tag isn't `v`
   plus the version in `pyproject.toml`, builds with `uv build`, and publishes from the GitHub
   environment `pypi`.

To try a build first, push its branch and run the workflow by hand (**Actions → Release → Run
workflow**). It runs the same checks and build, skips the tag check, and publishes to
[TestPyPI](https://test.pypi.org/p/t3rig) from the environment `testpypi`. TestPyPI refuses a
version it already has, so a second run of the same version fails; bump the version for each
trial. Check it with:

```sh
uv tool install --index-url https://test.pypi.org/simple/ \
  --extra-index-url https://pypi.org/simple/ 't3rig==X.Y.Z'
t3rig --version
```

The extra index supplies the dependencies TestPyPI doesn't have. uv searches the extra index
before the main one, so without the pin it could install a release from PyPI instead; pinning the
trial version makes sure the TestPyPI build is the one tested.

**Once, before the first publish**, the operator sets up PyPI and TestPyPI:

- Create an account on each, with two-factor authentication.
- On each, add a pending trusted publisher (PyPI: **Account settings → Publishing**) with:
  - PyPI project name: `t3rig`
  - Owner: `stfngrt`
  - Repository name: `t3rig`
  - Workflow name: `release.yml`
  - Environment name: `pypi` on PyPI, `testpypi` on TestPyPI
- In the GitHub repository, create the environments `pypi` and `testpypi` (**Settings →
  Environments**), and restrict `pypi`'s deployment to tags matching `v*`, so that only a release
  tag can publish to PyPI.

## The board

Work on t3rig goes through t3rig, on <https://gitlab.com/stfngrt/t3rig/-/boards>, with the
`tasks.yaml` in this repository. {doc}`workflow` follows a card all the way.

- **`t3rig run` runs in the main checkout.** Its tasks use `auto` mode, so sign in with
  `t3rig login --access auto`.
- **A {term}`lead` runs the work with the operator:** a T3 thread that writes the cards, answers the
  steps' questions first and checks what comes back. It follows
  [docs/agents/lead.md](https://github.com/stfngrt/t3rig/blob/main/docs/agents/lead.md). The
  operator approves each spec and each merge. Only a simple change they asked for needs no card: the
  lead merges its small pull request itself once the checks pass.
- **The code is on GitHub.** The builder commits, pushes and opens the merge request there,
  and the card waits in Approve. After a merge, t3rig goes live by itself: it fast-forwards the main
  checkout and restarts the systemd user service `t3rig` through the helper `t3rig.update`, which
  brings back the previous version if the new one doesn't start or doesn't poll within a minute. Until a change is live, t3rig works with
  the old code and the old `tasks.yaml`. It stops if the main checkout has changes or isn't on `main`,
  so keep it clean.
- **After a simple change, the lead updates and restarts by hand,** since t3rig notices only the
  merge requests of cards: pull in the main checkout, then restart the service.
- **Tasks start from `origin`'s default branch,** so keep `origin` pointed at the repository you merge
  to, on GitHub.
