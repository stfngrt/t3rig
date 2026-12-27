# Development

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv run t3rig --version
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## Building these docs

The docs dependencies are in the `docs` dependency group, which `uv run` installs by default.

```sh
uv run sphinx-build -W -b html docs docs/_build/html
```

Warnings fail the build. The CLI reference is generated from `t3rig.cli.build_parser`, so it needs
no manual updates. The site is deployed to GitLab Pages (<https://stfngrt.gitlab.io/t3rig/>) from `main`.

## Releasing

t3rig is published to PyPI as [`t3rig`](https://pypi.org/p/t3rig) by
`.github/workflows/release.yml`, with [trusted
publishing](https://docs.pypi.org/trusted-publishers/): no token is stored anywhere.

1. In the release pull request, set `version` in `pyproject.toml` to the new `X.Y.Z`, and move the
   "Unreleased" entries in `CHANGELOG.md` under a heading for that version.

   For the **first** release only, make `uv tool install t3rig` the install step in `README.md`, and
   drop "(not yet released)" from the version's heading in `CHANGELOG.md`.
2. After it's merged, tag the merge commit and push the tag:

   ```sh
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

   The workflow runs the checks (ruff, pytest and the `-W` docs build), fails if the tag isn't `v`
   plus the version in `pyproject.toml`, builds with `uv build`, and publishes from the GitHub
   environment `pypi`.

To try a build first, run the workflow by hand (**Actions → Release → Run workflow**). It runs the
same checks and build, skips the tag check, and publishes to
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
`tasks.yaml` in this repository. Move an issue to Ready and run `t3rig run` in the main checkout. A
person looks at the finished {term}`worktree`, commits it and opens the merge request. Tasks start
from `origin`'s default branch, so keep `origin` pointed at the repository you merge to.
