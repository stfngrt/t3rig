# Changelog

All notable changes to t3rig. Versions follow [Semantic Versioning](https://semver.org/); while
the version is 0.x, a minor version can change behaviour.

## 0.1.0 (not yet released)

- **A more compact board.** Cards show the next action and open beside the board. Change how many run
  at once in the bar, and see a message when something needs you. Onyx joins the six themes.
- **Write cards on the board,** with "New card": a title, a text and the workflow. "Create in Ready" is your yes.
- **Send a spec back with changes** from the pages. Its author writes it again, and nothing gets built.
- **The result at a glance:** a card in Approve and a finished one say what's different, with pictures, how the checks and the
  review ended, what's still open and where the code is. t3rig asks builders for these headings in their report.

- **With labels on GitHub, the oldest card in Ready starts first.** Until now it was the newest.
- **`uploads` in `tasks.yaml`** names more hosts whose pictures the pages show, such as where a project's board was before.
- **The board is the interface:** t3rig works a GitLab or GitHub issue board, one T3 thread per
  step of a card. Commands: `login`, `check`, `setup`, `preview` and `run`.
- **`setup`** creates the GitLab board, its columns and labels.
- **`run`** serves a live page of the board, with each card's steps and thread links. Finished steps
  are kept in a history.
- **`returns_to` and `waits`** say what a task can do. Until now that depended on the names `review`,
  `implement` and `coordinate`, so add them to an existing `tasks.yaml`.
- **Specs:** `writes_spec`, `comments` and `then` let a workflow turn a rough idea into a spec in the
  card's description, and wait for approval before building.
- **A daily paper:** a front page on the last 24 hours, its stories and the work behind them, with an
  archive. Write it from the page, every day at a set time, or with `t3rig paper`.
- **The history and the papers are in a SQLite database** beside the file of running work.
  `t3rig paper` now prints the paper's date instead of a file.
- **Work the board from t3rig's own page:** drag cards, choose workflows and approve specs.
- **Agents' texts are formatted on t3rig's pages:** why a card stopped, on the board and in "Needs you", and
  what each step said, in the paper, also in older ones. Headings, lists, tables, code and links are shown as
  such instead of raw Markdown. HTML in a text is shown as text, and images as links, except
  pictures uploaded to the project's own tracker or code host: those are shown if they're written as Markdown with
  the full address. What GitLab and GitHub write when a file is dropped into a comment stays text.
- **A page for each card,** with its description, steps and comments, where you can answer it: send an answer,
  accept all recommended answers, approve a spec, or send a merge request back with changes. "Needs you" shows
  the questions with the same box. An answer to an outdated question is refused, and nothing is posted twice.
- **Finished cards stay on the pages:** the new page "Done" lists them with a search and filters, and each card
  keeps its page, with how it ended, its steps and comments. The paper's links lead there. t3rig keeps the
  copies in its database, also of merge requests, and reads the older merge requests once. The version before still
  works with that database.
- **"Needs you" starts with what holds up other cards,** then the longest wait, and says how long each card has
  waited. A card whose merge request is missing or incomplete no longer shows up as a spec to approve.
- **Renew the T3 sign-in from the page:** from three days before it ends, "Needs you" starts with it and has a
  "Renew" button. The Settings page always shows its access level and until when it lasts, with the same button.
  Renewing keeps the access level, and a failed renewal keeps the old sign-in. A running t3rig now uses a new
  sign-in at once, also one from `t3rig login`, which no longer saves one that T3 gave no end.
- **Use the pages from your phone or another computer:** `t3rig run --host <address>` serves them on the network
  for paired devices, and `t3rig pair` shows a code that pairs one. A paired device can do everything the pages
  can do on this computer. The Settings page lists the devices and removes them. **If you use `--host` today:** the
  pages at that address could be read by anyone and now need pairing, `127.0.0.1` is served as well, and an
  address that isn't there no longer stops the start.
- **`talks`:** a step can ask the operator questions in rounds, in one thread, answered on t3rig's pages, in T3 or on
  the card. This repository's `spec` and `implement` steps use it.
- **"Needs you" asks one question at a time, and only what the lead can't answer.** Each has choices to pick from, the
  recommended one first, and "Something else". You can send some answers now and the rest later. Every question goes to the
  lead first, and to you if it passes it on, or after 15 minutes. What it answered for you is listed with its reason, and you can
  say that you see it differently. When all are answered, the card goes on by itself, and its page keeps who answered what.
  The lead has three new commands: `t3rig questions`, `answer` and `pass-on`. t3rig tells agents how to ask, so
  instructions don't have to. The version before still works with the database.
- **The lead asks you on the pages too,** such as whether it may merge. Its questions are in "Needs you" and on the card's page,
  marked "From the lead", with choices like an agent's. Your answers go to its thread, once all of a round are there, and
  t3rig keeps them word for word. New commands: `t3rig ask`, `t3rig withdraw` and `t3rig questions --id`. If an update
  fails, the version before ends the lead's open questions, which then have to be asked again.
- **The new page "Decisions"** has everything you decided and what the lead answered for you, each with a number that stays, such
  as D12. Answers and approvals on the pages are recorded by themselves, also those from before, and the lead writes down what you decide
  in T3 with `t3rig decide`. `t3rig decisions` looks them up. "Answered for you" has moved there from "Needs you". The version before
  still works with the database.
- **`t3rig answer --accept` refuses a text on stdin** instead of dropping it.
- **A running t3rig keeps its own pages while it goes live,** instead of reading those of the version it's about to start.
- **Moving a card to Ready no longer accepts the recommended answers.** While a question is open, t3rig's pages refuse it, and a
  move in the tracker without a comment is undone. **If you relied on that:** press "Take all recommendations", then send.
- **"Its checks passed"** replaces "Everything passed" at a merge request, which could stand right above "Nobody
  reviewed this".
- **An open "Done" page no longer misses a card** that finished while the page was being put together.
- **`lead`** makes a T3 thread the project's lead. t3rig messages it when a card stops or is done,
  when a card's thread waits for a person in T3, when a card in progress or in review has no run,
  and when its polls have failed for 10 minutes and once they work again. Each is sent once, also
  across a restart.
- **The lead is woken regularly:** with `wake_lead_minutes` in `tasks.yaml`, t3rig messages it when it has
  heard nothing for that long and cards are open: once for the board as it is, and again only after a
  card, a step or a waiting merge request changed. While an agent works, it's woken without a change too,
  after twice the time each time. This repository sets 30.
- **The lead hears of everything that needs it:** messages about Needs answer, Approve and Done are tried
  again until they arrive, also across a restart. It's also told of your new comments on cards and open
  merge requests, of questions answered in T3, and of cards with wrong workflow labels. Agents must sign
  their comments with a 🤖 line, or they count as yours.
- **Ready is the queue:** with `merge_requests`, a card keeps its place in `max_parallel` from when its
  builder starts until it's merged and live, closed or withdrawn. With one place, no other card that
  builds starts while a merge request waits for you. The board page says what the first card in Ready
  waits for.
- **Specs and plans go on while a merge waits:** a card that builds nothing to merge starts when fewer
  cards than `max_parallel` have an agent at work, past cards in Ready that wait for a place.
- **A "Merge requests" page,** with `merge_requests`: every open one, also without a card, with the state
  the code host gives it, what happens next and who does it, and all that were merged or closed, with whether they're live. "Needs you" shows
  the same states. Its number, and the paper, now leave out cards in Approve that only have to wait, such as
  for running tests.
- **A Settings page:** change how many cards are worked on at once, each step's model and effort, each
  workflow's `reviews` and how often the lead is woken, without a pull request or a restart. t3rig writes the change
  into `tasks.yaml` and leaves everything else in the file as it is. The page says what isn't in git yet, and goes back to
  git's value with a button. Other settings can only be changed in the file, except
  those in the next entry.
- **A workflow is edited as a diagram:** drag its steps, drag roles in, and drag the dashed arrow of a check to the step it sends
  cards back to. It works with the keyboard and on a phone too.
- **Roles and workflows can be removed while they're still used:** the page lists what changes with it, and does it all after one yes.
- **Manage roles, workflows and tags on the Settings pages:** create, copy, change and remove them, with each role's
  instructions and what it may do, and put a workflow's steps in order by dragging or with the keyboard. It's all
  written into `tasks.yaml`, and "Not in git yet" lists what differs from the last commit, with a way back. A new role or workflow gets its label in the
  tracker, and the page "Tags" changes the labels' colours and descriptions. A role can only be allowed more on the computer t3rig runs on, up to the level of the T3 sign-in. The docs now say role for
  what `tasks.yaml` has under `tasks`.
- **A card at work keeps the steps it started with** when its workflow changes, on the page or in `tasks.yaml`. Until now it
  stopped. `t3rig check` warns about a check whose `returns_to` isn't an earlier step.
- **Settings that aren't committed stay when a merge goes live,** also if it changes `tasks.yaml` too, and when t3rig goes
  back to the version before. `python -m t3rig.update pull` does the same for a merge without a card.
- **A model or effort that T3 doesn't know stops only its card,** in Needs answer with T3's reason. t3rig
  used to try again at every poll, and the card held up the others.
- **This repository's lead answers question rounds first,** and passes on what it can't. The merge request
  lists its answers.
- **Docs:** the workflow page opens with an overview of a card's way from an idea to running, and the
  daily paper's section says what it's for.
- **A card with two column labels stops only itself.** It used to make every poll fail. The board page
  shows it in a "Two columns" section, "Needs you", the paper and `t3rig preview` list it, and the
  lead is told once. Remove one of the labels in the tracker to let it go on.
- **`AGENTS.md`** from the project's checkout is given to every thread.
- **Finished threads are settled**, not archived, so they're in T3's Settled list. A thread that
  never got its task is still archived.
- **From Ready to merged and running:**
  with `merge_requests: true`, steps commit, push the card's branch and open its merge
  request, and the card waits in a new column, Approve, which `setup` creates. Merging it is the yes;
  moving the card back to Ready is a no, which sends it back to the builder with the merge request's new
  comments. t3rig sends a waiting merge request back to the builder if the default branch moved on,
  it has a conflict or its pipeline failed. After a merge, `go_live` runs the project's own command in
  its main folder, one card at a time, and t3rig closes the card and removes its worktree.
  `t3rig.update` restarts t3rig itself and brings back the previous version if the new one doesn't
  poll.
- **The code can live on another host than the board:** `code` in `tasks.yaml` names it, and
  `merge_requests` works with GitHub's pull requests too, in every combination with GitLab. `t3rig check`
  warns if `origin` is another repository. Without `code`, everything is where the board is, as before.
- **Trackers and code hosts are pluggable:** each service is one file in `t3rig/services/` behind two
  contracts, and is registered in one place. Every service has to pass the same tests. GitLab and GitHub
  work as before. `t3rig check` now warns if `glab` or `gh` is needed and isn't installed.
- **Only comments from people with access reach agents,** on cards and merge requests: on GitLab members
  with at least the Planner role, on GitHub people who can write. If t3rig can't find out who that is,
  the poll fails and is tried again. This also changes projects without `code`.
- **Merge requests from forks are ignored,** also on GitLab and without `code`. Until now, one from a
  branch with the same name was taken for the card's own.
- **This repository's workflows:** a card starts with its build, and the builder asks when it has a real question.
  There's no separate step `ready-check` any more, and no workflow `build`: an approved spec goes on with
  `change`. The same goes for `examples/start.yaml`. Specs start with `## Summary`. The builder runs
  every check in `docs/development.md` itself; t3rig runs none. `review` also looks for docs the change
  makes untrue, loosened checks, and the operator's own words.
- **This repository's cards get a level** that fits how unclear and how risky they are. Two new
  workflows: `small` only builds, and `careful` ends with `try-it`, an agent that uses the result
  with a throwaway project after the review. The lead picks the level by the rule in
  `docs/agents/lead.md` and says why on the card. A spec's summary names the level for its build,
  and the builder stops if the work turns out bigger or riskier than its level.
- **A card whose go-live works on the second try is finished.** t3rig used to start it again right after
  closing it. A card that goes back from Approve and whose builder can't start is now tried once in that
  poll, not twice, and ends in Needs answer only. It could be left with the label In progress too.
- **Pause t3rig, and carry on from the same point:** with a button on the board page, or `t3rig pause` and
  `t3rig resume`. Agents that are working finish their step, and nothing new starts until someone
  resumes, also across a restart. Merges still go live. Every page shows a pause, and `/api/board` has it
  as `paused`.
- **Comments on a card win over an older reply:** if a question round is answered on the card and in T3,
  only the agent's reply to the comments counts. Without comments, its reply to the answer in T3 counts,
  and it's no longer told to go with its recommended answers.
- **Long texts no longer stop a paper or a card.** T3 takes at most 120,000 characters in one message. On a
  busy day the paper's records are shortened to fit, with every card and change still in them. For a
  step, older comments are shortened or left out, with their links. If the rest is still too long, or
  the answers to a question round are, the card goes to Needs answer and says what's too long.
- **One number says how often cards are reviewed:** `reviews` in a workflow, from 0 up, is how often each of its
  checks may look at a card. With 0 no check runs, with 1 its findings are fixed and not looked at again, and from 2 up
  it looks again after a fix. Change it on the Settings page or in `tasks.yaml`. Findings no longer stop a card with
  "Review limit reached". Where you decide, t3rig says "Nobody reviewed this" or "Not checked again" if that's so: in the
  card's comment, on its pages and to the lead. **It replaces `max_review_rounds` and `check_once`,**
  which are refused now: use `reviews: 1` if every check is in `check_once`, and else the value of `max_review_rounds`.
  This repository uses 1.
- **A check that isn't needed again after your no is skipped:** the first check after the builder can say so with a
  `T3RIG SKIP` line that names the paths that may differ. t3rig compares the files itself and runs the check if any other
  changed, or in any doubt. The card's comment and the pages say which check was skipped and why, and the lead hears
  which. In this repository, a small correction to a `careful` card, such as in a test, no longer costs a second try-out.
- **The same builder does the fixes:** a card that goes back to a step goes on in that step's thread, with
  only what's new, changed instructions included. Checks always get a new thread. If the old one can't be used,
  a new one starts and the card says why.
- **This repository's reviewer comments on the code lines** of the pull request. The builder answers each
  comment and resolves it.
- **Work goes on by itself after a usage limit:** if Claude's limit stops an agent, its card keeps its place,
  and the agent is told in the same thread to go on once the limit has reset. The board page says when. The
  card used to go to Needs answer, and its finished steps ran again.
- **A connection that hangs can't stop the board:** `git fetch` while going live is stopped after a minute,
  like t3rig's calls to `glab` and `gh`. The card then goes to Needs answer with that reason.
- **t3rig always stops within 80 seconds,** also with a browser that stopped sending or reading at `127.0.0.1`.
  Such a request used to keep it running until systemd killed it. The log names what was cut off, in one line,
  and what a stop of over 10 seconds waits for.
- **The lead hears why** a card is in Needs answer, in t3rig's own words.
- On GitLab, cards are taken in board order, agents don't see internal notes, and replies can't run
  quick actions.
- **Removed:** OpenRig-compatible rigs and seats, with `validate`, `up`, `ps`, `send`, `log`, `stop`,
  `down`, `watch` and `serve`. `t3rig tasks tasks.yaml` is now `t3rig run`.
- **What an older t3rig kept is no longer read:** a history in `.history.jsonl` and papers in a `.papers` folder,
  from before the database, and settings in a `.settings.json`. The files stay where they are. Nor does t3rig fill in
  what older versions left out of a running card or a question round. **If your copy is older than
  commit `7a21c62`:** update to that commit first, start it once with `t3rig run`, and then update to this version. If a
  much older t3rig is to go live with this version by itself, that stops before anything restarts, and says the same.
- **t3rig's own code, merge requests, checks and docs site are on GitHub again.** Its board stays on
  GitLab.
- **A user guide with pictures:** the docs start with the questions of someone who uses t3rig, and then explain the ideas
  behind it. `examples/start.yaml` is the file to copy for a first project.
- **The pages have a new look, and you choose it:** a calmer layout, with the paper as a sheet of newspaper, and six themes in
  light and dark. The Settings page has the theme, your own main colour, light or dark, the board's layout and the text size, in
  `tasks.yaml` as `theme`, `main_color`, `light_or_dark`, `board_layout` and `text_size`. Long texts on a finished card's page
  start as they're written, and no text scrolls in a box of its own.
