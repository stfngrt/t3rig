# Working on t3rig

t3rig puts this file at the top of every thread it starts for this project, so it holds only what
applies to all of them.

- **Stay in your own worktree.** Never edit, switch branches or run git commands that change anything
  in the project's main checkout: the live board runs from it, and other threads work beside you.
- **Know who does what,** and how planning hands over to the lead:
  `docs/agents/working-together.md`.
- **No subagents.** If part of the work can be built or checked by itself, start a T3 thread for it
  with `t3_thread_launch`, in its own worktree (`workspaceStrategy`), so the operator can see and join
  it. Commit what it starts from first, and say which files each of you owns. Follow it with
  `t3_thread_wait`, then merge and check its work yourself. Most work is too small for this.
- **Don't write in other steps' threads.** What another agent has to know goes in your report, or as a
  question to the lead if your step may ask.
- **Finish before you report.** The end of your turn is your result, so end it only once everything
  is in your worktree and checked, with no thread of yours still running. A step that may ask
  questions (`talks`) ends a turn with them instead, and carries on when they're answered.
- **The cards, the code, its merge requests and their checks are on GitHub,** which calls merge requests
  pull requests. Name a card `#<n>`, but never with "Closes" or the like: t3rig closes it itself, once it's
  live. Cards from before the move to GitHub stay on GitLab: name those by their full GitLab link.
- **Read first:** `docs/glossary.md` for the words to use, the pages in `docs/` that describe what
  you're working on, and `docs/development.md` for the checks to run.
- **When something went wrong that could happen again,** fix what let it through (a test, the task's
  instructions or the page that was wrong) as part of the work, and write no separate lesson. If it
  doesn't belong in your card, say so in your report: the lead makes the simple change or writes a
  card. What agents may do changes only with the operator's yes.
- **Never** merge, approve, publish, close a card, or move a card to Ready, unless you're the lead
  (`docs/agents/lead.md`) and it says you may. A card's step may commit, push the card's own branch
  `issue-<n>` and open or update its merge request, when its instructions say so. Never push anywhere
  else. Never put a private address or token in anything posted.
