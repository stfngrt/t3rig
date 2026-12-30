# How do I start?

Install t3rig, copy one file into your project, sign in, and move a small card to Ready. This page takes you from
nothing to your first finished card.

```{picture} board
The board with five columns: Ready with two cards, In progress, In review, Needs answer and Approve with one each. Every card shows its steps.
```

## What you need

- **Your project on GitLab,** and a clone of it on this computer. With GitHub, see [what's different](../tasks.md#use-github-instead).
- **[T3 Code](https://t3.codes),** running, with its `t3` command, with Claude signed in, and with that clone added as a
  project.
- **[`glab`](https://gitlab.com/gitlab-org/cli),** GitLab's command, signed in with `glab auth login`. Your account must be
  allowed to edit issues, labels and boards.
- **[uv](https://docs.astral.sh/uv/),** which installs t3rig.

## Set it up

1. Install t3rig:

   ```sh
   uv tool install git+https://github.com/stfngrt/t3rig
   ```

2. In your project's folder, fetch the [example for a first project](https://github.com/stfngrt/t3rig/blob/main/examples/start.yaml)
   as `tasks.yaml`:

   ```sh
   curl -o tasks.yaml https://raw.githubusercontent.com/stfngrt/t3rig/main/examples/start.yaml
   ```

   In it, set `repo` to your project, such as `example/app`. To use Codex instead of Claude, change each `provider` to
   `codex`. Then commit the file and push it.

3. Sign in to T3. `auto` lets agents work without asking you for each command: [what that means](safe.md).

   ```sh
   t3rig login --access auto
   ```

4. Check the file, and create the board with its columns and labels. Nothing that exists is changed.

   ```sh
   t3rig check
   t3rig setup
   ```

5. Start t3rig, and leave it running:

   ```sh
   t3rig run
   ```

Now open <http://127.0.0.1:8765/board>. This is where you see and steer everything.

## Your first card

1. **Create an issue in GitLab** for something small, such as "Say in the README who to ask for help". Write in a sentence
   or two what you want.
2. **Move it to Ready.** Within half a minute it's on the board page, under "Not started". Choose "Ready" in its "Move to"
   list, or drag it there. That's your yes, and the first agent starts.
3. **Watch it, or don't.** The card moves by itself through In progress and In review.
4. **Look at "Needs you"** when a number appears there. It's [a question](questions.md), or the finished result.
5. **Merge the merge request** in GitLab if you like the result. If not, [say what should change](approve.md).

At its next look at the board, t3rig sees the merge, moves the card to Done and closes it.

## Bring changes into use by itself

If your project has a command that does this, such as a script that updates your website, put it into `tasks.yaml` as
`go_live`. The example has a line for it. After each merge, t3rig then brings this folder up to date and runs the command in it.
So keep the folder on its main branch and without changes of your own. Restart t3rig after you change the file by hand.

## If something doesn't work

`t3rig check` names what's missing. `t3rig preview` shows what would happen to each card, without doing it. To stop
t3rig, press Ctrl-C: nothing gets lost, and the next `t3rig run` carries on.

**Next:** [write a card that works](ask.md). **To look something up:** [the board and `tasks.yaml`](../tasks.md).
