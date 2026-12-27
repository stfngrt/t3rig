# Permissions

T3's `/mcp` tools need a sign-in, which also sets the {term}`access level`:

```sh
t3rig login --access auto-accept-edits
```

A task's `mode` in `tasks.yaml` decides what its agent may do without asking, from most to least
restricted. It can't be above the level you signed in with.

| `mode` | Roughly |
|---|---|
| `approval-required` (default) | Anything that changes something waits for a person |
| `auto-accept-edits` | File edits run; other commands can wait |
| `auto` | Runs on its own, with T3's own checks |
| `full-access` | Runs anything |

Each thread starts idle, and gets its task only after T3 confirms the mode, provider, model and
effort. If they don't match, t3rig archives the thread and blocks the card. When an agent asks for
permission, answer in T3; the page marks the card as needing you.

The credential is in `~/.config/t3rig/credentials.json`, readable only by you, for 30 days.

## Not a security boundary

- Modes make an agent ask before acting. They don't isolate it: an agent that may run shell commands
  could use your `t3` or `glab` login.
- "Do not edit files" in a check's instructions is guidance, not a read-only filesystem.
- Anyone who can move a card to Ready can start agent work, and anyone who can comment on a card can
  put text in front of its agent. On a public project, check a card's comments before approving it.
