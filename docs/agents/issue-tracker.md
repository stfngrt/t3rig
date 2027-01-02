# Issue tracker: GitHub (stfngrt/t3rig)

Issues live at <https://github.com/stfngrt/t3rig/issues>. Use `gh`, with `-R stfngrt/t3rig`.

- **Create:** `gh issue create -R stfngrt/t3rig --title "..." --body "..."`
- **Read:** `gh issue view <n> -R stfngrt/t3rig --json title,body,labels,comments`
- **Comment:** `gh issue comment <n> -R stfngrt/t3rig --body "..."`

Start everything an agent posts, on issues and merge requests, with a line saying which agent wrote it,
such as `🤖 Claude`: posts go out under the owner's account, and one without that line counts as the
operator's. The merge requests are there too, and share their numbers with the issues. The board's columns
are labels, named in `tasks.yaml`. Moving an
issue to **Ready** approves it: only the operator does that, or the lead within `lead.md`.
Who creates cards is in `working-together.md`.

**Cards that ended before the move to GitHub** are at <https://gitlab.com/stfngrt/t3rig/-/issues?state=closed>, and on
t3rig's page "Done". Read one with `glab issue view <n> -R stfngrt/t3rig --comments`, name it by its full link, and
write nothing there. Pictures are still uploaded to that GitLab project, as the builder's instructions say: GitHub has no
address to upload them with.
