# Issue tracker: GitLab (stfngrt/t3rig)

Issues live at <https://gitlab.com/stfngrt/t3rig/-/issues>. Use `glab`, with `-R stfngrt/t3rig`.

- **Create:** `glab issue create -R stfngrt/t3rig --title "..." --description "..."`
- **Read:** `glab issue view <n> -R stfngrt/t3rig --comments`
- **Comment:** `glab issue note <n> -R stfngrt/t3rig --message "..."`

Start everything an agent posts, on issues and merge requests, with a line saying which agent wrote it,
such as `🤖 Claude`: posts go out under the owner's account, and one without that line counts as the
operator's. The merge requests are on GitHub: use `gh`, also with
`-R stfngrt/t3rig`. The board's columns are in `tasks.yaml`. Moving an
issue to **Ready** approves it: only the operator does that, or the lead within `lead.md`.
Who creates cards is in `working-together.md`.
