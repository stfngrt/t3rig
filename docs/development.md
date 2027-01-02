# Development

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv run t3rig --version
uv run pytest
uv run pytest -m browser
uv run ruff check .
uv run ruff format --check .
uv run sphinx-build -W -b html docs docs/_build/html
```

Whoever builds a card runs all of these, and fixes and repeats until they pass, before opening the
merge request. GitHub then runs them again as the independent check, in `.github/workflows/ci.yml`, as
`lint`, `format`, `test`, `browser` and `docs`. A merge request can't be merged until all five have passed. The
merge rules on GitHub refer to those names, so change them only together.

**Agents share one small computer, so take turns.** Start every test run, the browser tests too, with a
lock that all of them use:

```sh
flock /tmp/t3rig-tests.lock nice uv run pytest -q tests/config/test_settings.py
```

- **It waits while another run is going,** which isn't a hang. Give it a long timeout, or run it in the background.
- **Never run parts of the suite at the same time.** On a busy computer that's slower, and tests that wait for something fail.
  Only GitHub's checks do, with `-n auto`.
- **While you work, run only the tests that your change concerns.** Run the whole suite and the browser tests once, at
  the end. After a fix, repeat what failed and what the fix touches: GitHub runs everything again.
- **Repeat a test many times, or under load, only to find one that fails at random.**
- **End your try-outs, servers and browsers** when you're done with them, and remove your own files from `/tmp`, which
  can be kept in memory.

**What makes a test slow here,** and what to do instead:

- **Starting a try-out, `t3rig` or a browser page** costs a second or more. Do it only for what needs the real program or
  real scripts, and check everything that shares a start in one test. Otherwise call the code directly.
- **A row in `parametrize` sets everything up again.** Add one only for another path through the code. For more values on
  the same path, loop over them in one test.
- **Waiting a fixed time.** Wait for what should happen, with a generous limit that only a failure reaches. In a try-out,
  `go("wait", …)` has t3rig poll at once.
- **A time that t3rig itself waits,** such as `CUT_SECONDS`: make it a name in the module, and shorten it in the test.
- **Hours of polls.** Move the clock past the moment that matters, not through a whole day.
- **A test nobody needs.** Ask what would go wrong if it broke. Keep it if work or an answer could be lost or doubled, or
  if it's about going live, signing in, what agents may do, or a bug that happened. Leave out what another test covers,
  exact wording that nobody relies on, and what checks Python, git or a stand-in.

`tests/conftest.py` already shares templates, parsed files and an event loop between tests. `uv run pytest --durations=20`
shows the slowest.

**The browser tests** in `tests/pages/test_browser.py` check the pages' own scripts in a real browser, on
[try-outs](#trying-t3rig-out). They take a minute or two, so a plain `pytest` leaves them out.
Install the browser once, and again after an update of `playwright` in `uv.lock`:

```sh
uv run playwright install --only-shell chromium   # Into ~/.cache/ms-playwright.
uv run pytest -m browser
```

Without the browser they're skipped, and the result says how many: that isn't a pass. On GitHub, `browser` installs it,
and fails without it. If the browser itself doesn't start, it may miss system libraries:
`uv run playwright install-deps chromium` installs them, with `sudo`.

**Tests can't reach the real T3 or its sign-in:** `tests/conftest.py` gives each a home folder of its own, with a
made-up sign-in and a `t3` that only fails.

## Where things are

| Folder in `src/t3rig` | What it's for |
|---|---|
| (top) | The commands, and `update.py`, which updates t3rig itself |
| `work/` | Working the board: which step runs next and what it's told |
| `config/` | `tasks.yaml`: read, checked and changed |
| `services/` | GitLab and GitHub, and the contracts for them in `boards.py` |
| `t3/` | T3 Code |
| `checkout/` | Git folders, and going live |
| `store/` | What t3rig keeps on this machine |
| `pages/` | The web pages and the paper. `templates/` has a folder for each page and `shared/`, and `static/vendor/` the files from others |

`tests/` has the same folders. The stand-ins, the try-outs and the pictures are in `tests/helpers/`.

## Trying t3rig out

`tests/helpers/tryout.py` starts throwaway projects to use t3rig on, without GitLab, GitHub or T3. Each has its
own folder, git remote, state and page port, and stand-ins for `glab`, `gh`, `t3` and T3's `/mcp`. The
real `t3rig` command and real git run against them, and you play the operator and the agents. It needs
Linux. This takes a card from Ready to live:

```sh
alias tryout='uv run python tests/helpers/tryout.py'
tryout start one
tryout t3rig one run                       # Stays running, with its page. Polls each second.
tryout add one 1 --title "Say hello" --label workflow::build
tryout wait one 1 implement                # Until that step is at work on card 1.
tryout push one 1 --file hello.txt --text hello   # Commit, push and open the pull request.
tryout t3rig one pause
tryout end one 1 "Built it."               # The agent's reply. Adds the line T3RIG DONE.
tryout wait one 1 "In review"              # The review doesn't start while t3rig is paused.
tryout t3rig one resume
tryout wait one 1 review
tryout end one 1 "Looks right."
tryout wait one 1 Approve
tryout merge one 1
tryout wait one 1 closed                   # Live: see live.txt in its folder.
tryout show one                            # Cards, comments, threads and what was sent to them.
tryout stop one                            # Stops all of it and removes its folder.
```

In a script, use a function instead of the alias: `tryout() { uv run python tests/helpers/tryout.py "$@"; }`.
`tryout --help` lists the rest, and `tryout <command> --help` its options:

- **The board on GitHub too:** it's on GitLab and the code on GitHub, unless you start it with a `--tasks` file whose
  `tracker` has `kind: github`. Cards and pull requests then share their numbers, and the pull request of card 1 is 501.
- **Several at once:** give each its own name, such as the card's number and a word (`45-pause`).
- **Any t3rig command** runs with `tryout t3rig <name> …`, also one that reads stdin, such as
  `echo Green | tryout t3rig one answer 1 1 --because "the logo"`. `run --once` polls once. To see what a stop
  halfway does, use `tryout halt <name>`, with `--hard` for a crash, and then `run` again.
- **The lead asks:** `tryout t3rig one ask --card 1 < round.md` and `withdraw` run in the lead's thread. `show one`
  has what that thread was sent. `start one --no-lead` makes a project without a lead.
- **A check [isn't needed again](tasks.md#skipped-checks)** after a no: end the reply of `review` with that line, as in
  `end one 1 $'Fine.\nT3RIG SKIP try-it [tests] Only a test changed.'`.
- **The agents' other replies:** `end --line "T3RIG CHANGES"` for findings, `--line "T3RIG BLOCKED"`, and
  `--line ""` for [questions](tasks.md#questions), such as `end one 1 "$(cat round.md)" --line ""`. A `ready-check` can end with
  `--line "T3RIG WAIT #2"`. Both `ready-check` and `implement` can ask. `--status failed` is a run that broke. This is one that Claude's usage
  limit stopped, with a reset time that's soon: `end one 1 "You've hit your 5-hour limit · resets 3:20pm (Europe/Berlin)" --line ""
  --status failed`. t3rig goes on two minutes after that time.
- **The operator:** `say one 1 "Blue"` types in the T3 thread of the card's newest step. `comment`, also `--on pull`, `line` or `review`, `move` to a column, and `label`, which
  can also put a card in two columns.
- **Labels:** there are none at first. `tryout t3rig one setup` creates the ones t3rig needs, and the Settings
  page those of a new role or workflow. `labels one` lists them, and `fail one labels` lets the next call
  about them fail. `fail one labelling` does that to a change of a card's labels, `create` to a new card, and with `created` the card is
  there but t3rig doesn't hear of it.
- **Someone closes a card:** `close one 1`, with `--pull` to close its pull request without merging instead.
  `reopen one 1` opens the card again.
- **Pull requests:** `pull` opens one without a card, from a new branch, which then stands for the card in
  `checks`, `merge` and `comment`. A comment `--on line` blocks the merge until `resolve`. The page "Merge
  requests" shows all of this.
- **What goes wrong outside t3rig:** `checks` sets how the pull request's checks ended, or with `none` that it has none, and `fail` lets the
  next calls to `glab`, `gh` or `t3` fail, or only sending to or launching a thread. `hang` lets the next
  calls to `glab`, `gh` or `t3` never answer, until t3rig gives up after a minute, and `hang one move` only the
  next move of a card. With `git`, both are
  about the next `git fetch` in `app`, such as t3rig's when it goes live. T3 refuses a model whose
  name doesn't start with `claude-` or `gpt-`.
- **Paired devices:** `tryout t3rig one run --host 127.0.0.2` treats that address of this computer as the network
  address, which needs pairing. `tryout t3rig one pair` shows a code.
- **The T3 sign-in:** a try-out starts with one for 30 days at `auto`. `sign-in one 48` replaces it with one
  that ends in 48 hours, `sign-in one -1` with one that has ended, and `--access` sets its level. Renew it on
  the page or with `tryout t3rig one login --access auto`. `fail one renewal` lets the next renewal fail. The
  stand-in for T3 refuses a sign-in that has ended.
- **Its project** is in `app` in its folder, with a small `tasks.yaml` like this repository's. Beside
  that, it has a step `ready-check`, which asks and waits before the build in `change` and `careful`, and the workflow `build`
  without it. Change that one, or start with another: `start --tasks <file>`. A card's worktree is there
  too, for git by hand, such as `git merge origin/main` when its pull request is behind.
- **t3rig updates itself:** `start one --itself 7a21c62` makes a project that is t3rig at that commit, or with `.` as
  it is in this checkout. `service one start` runs it as systemd would, again after a crash, too.
  `push one 1 --version .` puts this checkout's t3rig into the card's pull request, and once that's merged the service
  updates itself. With `--broken` that version never polls, so the one before comes back.
  With `--broken starting` it ends as it starts. The helper waits 10 seconds here
  instead of a minute, and less for a broken version. `systemctl`, `systemd-run` and `uv` are stand-ins: they never reach the real service.
- **Nothing waits for good:** each command gives up after a limit and says where things are. A forgotten
  try-out stops itself after four hours; `stop` still removes its folder.
- **It can't reach the real ones.** Its T3 sign-in and T3's address are in its own folder. It refuses port 8765, t3rig's real state folder and a `tasks.yaml` for
  anything but `example/app`, such as this repository's.
- **`t3rig check` warns** that `origin` isn't `github.com/example/app`. That's right: it's a local folder.

If something is missing, add it there rather than writing other stand-ins. An unknown call fails and says
which one it is. `tests/helpers/test_tryout.py` takes a card through it, so a change to t3rig that needs more from the
stand-ins fails that test.

## The diagram of a workflow

It's the only part of the pages with a build step, since it uses [React Flow](https://reactflow.dev). Its source is in `diagram/`, and what's
built from it is in git too, in `src/t3rig/pages/static/vendor`: `diagram.js`, `diagram.css` and `LICENSE-diagram`. So only a change to the
diagram needs [Node](https://nodejs.org). After one, build it and commit both:

```sh
cd diagram
npm ci --ignore-scripts
npm run build
```

To update a package, change its version in `diagram/package.json`, run `npm install --ignore-scripts`, and build.

## The pictures in the docs

The pictures of the pages in `docs/_static/pictures` come from a try-out with made-up cards. One command makes
all of them again, in light and dark, in about two minutes:

```sh
uv run python tests/helpers/pictures.py
```

- **Run it when a change to a page shows on one of them,** then look at each picture before you commit it: nothing cut off, nothing private, no
  error on it. Compare it with its text on every page that uses it, too (`git grep -A1 "{picture}"`). It isn't part of the tests or of GitHub's checks.
- **They show `examples/start.yaml`,** the file that [the guide](guide/start.md) has people copy.
- **Together they may take 3 MB,** since they're in git. The command fails above that.
- **To use one,** write its name and a text for people who can't see it: a `picture` block, which `docs/conf.py` turns into the light and
  the dark one.

The drawings are in `docs/drawings`, as HTML and SVG that take the site's colours.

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

   For the **first** release only, make `uv tool install t3rig` the install step in `README.md` and
   `docs/guide/start.md`, and drop "(not yet released)" from the version's heading in `CHANGELOG.md`.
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

Work on t3rig goes through t3rig, on <https://github.com/stfngrt/t3rig/issues>, with the
`tasks.yaml` in this repository. {doc}`workflow` follows a card all the way. Cards that ended before the move
to GitHub are at <https://gitlab.com/stfngrt/t3rig/-/issues?state=closed> and on the page "Done".

- **`t3rig run` runs in the main checkout.** Its tasks use `auto` mode, so sign in with
  `t3rig login --access auto`.
- **A {term}`lead` runs the work with the operator:** a T3 thread that writes the cards, answers the
  steps' questions first and checks what comes back. It follows
  [docs/agents/lead.md](https://github.com/stfngrt/t3rig/blob/main/docs/agents/lead.md). The
  operator approves each spec and each merge. Only a simple change they asked for needs no card: the
  lead merges its small pull request itself once the checks pass.
- **The code is there too.** The builder commits, pushes and opens the merge request there,
  and the card waits in Approve. After a merge, t3rig goes live by itself: it fast-forwards the main
  checkout and restarts the systemd user service `t3rig` through the helper `t3rig.update`, which
  brings back the previous version if the new one doesn't start or doesn't poll within a minute. Until a change is live, t3rig works with
  the old code and the old `tasks.yaml`. It stops if the main checkout has changes or isn't on `main`,
  so keep it clean. Only `tasks.yaml` may have changes: the Settings page
  [writes them](tasks.md#live-settings), and they stay.
- **After a simple change, the lead updates and restarts by hand,** since t3rig notices only the
  merge requests of cards: `uv run python -m t3rig.update pull` in the main checkout, then restart the service.
- **Tasks start from `origin`'s default branch,** so keep `origin` pointed at the repository you merge
  to, on GitHub.
