# Changelog

All notable changes to t3rig. Versions follow [Semantic Versioning](https://semver.org/); while
the version is 0.x, a minor version can change behaviour.

## 0.1.0 (not yet released)

- **The board is the interface** ([ADR 0010](docs/adr/0010-the-board-is-the-interface.md)): t3rig works a GitLab or GitHub issue board, one
  fresh T3 thread per step of a card. Commands: `login`, `check`, `setup`, `preview` and `run`.
- **`setup`** creates the GitLab board, its columns and labels.
- **`run`** serves a live page of the board, with each card's steps and thread links. Finished steps
  are kept in a history file.
- **`returns_to` and `waits`** say what a task can do. Until now that depended on the names `review`,
  `implement` and `coordinate`, so add them to an existing `tasks.yaml`.
- **Specs:** `writes_spec`, `comments` and `then` let a workflow turn a rough idea into a spec in the
  card's description, and wait for approval before building ([ADR 0011](docs/adr/0011-the-description-is-the-spec.md)).
- **A daily paper:** a front page on the last 24 hours, its stories and the work behind them, with an
  archive. Write it from the page, every day at a set time, or with `t3rig paper`.
- **Work the board from t3rig's own page:** drag cards, choose workflows and approve specs
  ([ADR 0012](docs/adr/0012-the-pages-can-change-the-board.md)).
- **`talks`:** a step can ask the operator questions in rounds, in one thread, answered in T3 or on
  the card. This repository's `spec` step uses it ([ADR 0011](docs/adr/0011-the-description-is-the-spec.md)).
- **`lead`** makes a T3 thread the project's lead. t3rig messages it when a card stops or is done,
  when a card's thread waits for a person in T3, when a card in progress or in review has no run,
  and when its polls have failed for 10 minutes and once they work again. Each is sent once, also
  across a restart.
- **`AGENTS.md`** from the project's checkout is given to every thread.
- **Finished threads are settled**, not archived, so they're in T3's Settled list. A thread that
  never got its task is still archived.
- On GitLab, cards are taken in board order, agents don't see internal notes, and replies can't run
  quick actions.
- **Removed:** OpenRig-compatible rigs and seats, with `validate`, `up`, `ps`, `send`, `log`, `stop`,
  `down`, `watch` and `serve`. `t3rig tasks tasks.yaml` is now `t3rig run`.
