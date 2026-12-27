# Working on t3rig

t3rig puts this file at the top of every thread it starts for this project, so it holds only what
applies to all of them.

- **Stay in your own worktree.** Never edit, switch branches or run git commands that change anything
  in the project's main checkout: the live board runs from it, and other threads work beside you.
- **Work in parallel through T3.** If part of the work can be built or checked by itself, hand it over
  with T3's `delegate_task` and `isolation: "worktree"`, not with your own subagents. Commit what the
  other thread starts from first, say which files each of you owns, and merge and check the result
  yourself. Most work is too small for this: do it yourself then.
- **Finish before you report.** t3rig waits while your delegates run. Give your result, with its last
  line, once everything is in your worktree and checked.
- **Read first:** `docs/glossary.md` for the words to use, the decisions in `docs/adr/` that touch
  your work, and `docs/development.md` for the checks to run.
- **Never** move a card to Ready, merge, publish, or put a private address or token in anything posted.
