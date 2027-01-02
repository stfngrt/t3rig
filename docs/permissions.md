# Permissions

T3's `/mcp` tools need a sign-in, which also sets the {term}`access level`:

```sh
t3rig login --access auto-accept-edits
```

A task's `mode` in `tasks.yaml` decides what its agent may do without asking, from most to least
restricted. It can't be above the level you signed in with. The [Settings page](tasks.md#roles-and-workflows) can change it too, as
"May do".

| `mode` | Roughly |
|---|---|
| `approval-required` (default) | Anything that changes something waits for a person |
| `auto-accept-edits` | File edits run; other commands can wait |
| `auto` | Runs on its own, with T3's own checks |
| `full-access` | Runs anything |

Each thread starts idle, and gets its task only after T3 confirms the mode, provider, model and
effort. If they don't match, t3rig archives the thread and blocks the card. When an agent asks for
permission, answer in T3; the page marks the card as needing you, and the {term}`lead` is told once,
with a link to the thread.

The credential is in `~/.config/t3rig/credentials.json`, readable only by you, for 30 days. All t3rigs
on this computer share it.

**Renew it with the button "Renew"** on the page "Settings", which always shows the access level and until when
the sign-in lasts. From three days before it ends, "Needs you" starts with the same button. Or run `t3rig login`
again. A running t3rig uses the new sign-in without a restart.

- **The button never changes the access level:** it takes the one in the credential. For another level, run
  `t3rig login --access <level>`.
- **If renewing fails,** the old sign-in stays and the page says why.
- **If the credential is missing or can't be used,** such as when others can read it, there's no button, only
  the command to run.
- **The old sign-in** stays valid in T3 until it ends. To end it sooner, use `t3 auth session revoke`.

After it has ended, t3rig can't start or finish steps: cards stay in their columns and the board page shows
the error until you renew it. A poll that has to start or finish a step fails, and once polls have failed
for 10 minutes the lead is told. t3rig's messages go through the `t3` command, not this sign-in, so
they still arrive.

## Not a security boundary

- Modes make an agent ask before acting. They don't isolate it: an agent that may run shell commands
  could use your `t3`, `glab` or `gh` login.
- "Do not edit files" in a check's instructions is guidance, not a read-only filesystem.
- With `merge_requests`, the prompt lets steps commit, push the card's branch and open its merge
  request, and forbids merging, approving, closing the card and pushing anywhere else. That's
  guidance too: they use your `git`, `glab` and `gh` logins, which can do all of it. Protect the default
  branch where the code is, in GitLab or GitHub, and require a passed pipeline to merge.
- `go_live` commands run in the project's main folder under your account, without a sandbox, after
  every merge. Whoever can merge decides what they run.
- Anyone who can move a card to Ready can start agent work.
- **t3rig can't prove that a person answered a question.** On the pages, in a comment or in T3, an agent that may run
  commands could answer as you. Two things are certain: nothing sent with
  [t3rig's commands](tasks.md#lead-commands) ever counts as yours, only as the lead's, and an answer on the pages always
  belongs to the very question that was shown: if the lead changes anything in it meanwhile, the answer is refused.
- **An answer to one of [the lead's own questions](tasks.md#lead-asks) can approve something,** such as a merge, also from
  a paired device. So the point above weighs more there: an agent that posts an answer on the pages could say yes as you.
  In this repository, publishing and what agents may do are asked only in T3.
- `For: operator` in an agent's question is a hint, not a permission. The lead's command refuses to answer such a question
  without your words, but t3rig can't check that you said them. The page "Decisions" shows them to you.
- Anyone who can use the pages, paired devices too, can change the [settings on the page](tasks.md#settings), which t3rig
  writes into `tasks.yaml`: what roles are told, which ones a card goes through, and what they may do. `skills`, `merge_requests` and `go_live`
  can't be changed there.
- On the computer t3rig runs on, anyone who can use the pages can let a role do more, up to the level of the T3 sign-in.
  That includes an agent that may run shell commands.
- Anyone who can use the pages can set a workflow's [review rounds](tasks.md#reviews) to 0. Its cards then reach
  Approve without a review, and t3rig says so there. Merging stays with whoever may merge on the code host.
- t3rig's pages work only on this computer and on [paired devices](tasks.md#paired-devices), and other
  websites can't use them. That doesn't stop an agent that may run shell commands: it could answer a card
  there as you, renew the T3 sign-in, or pair a device.
- A paired device can do all that the pages can, such as writing and approving cards, which starts agents, except let a role do more:
  t3rig refuses that, whether by a change, a new role, a copy, going back or bringing one back. It can rewrite what a role is
  told, also one that already runs at `auto`. Remove a lost device on the page "Settings".
- Anyone who can open an issue writes its description, which agents do get. On a public project, read a
  stranger's card before approving it.

(network-address)=
## The network address

With `t3rig run --host`, [paired devices](tasks.md#paired-devices) can use t3rig's pages over the network. Without
pairing, that address shows and changes nothing. It's meant for a home network, and doesn't protect against:

- **Someone who can listen in on the network.** It's plain HTTP, not encrypted. They could read the pages and take
  over a pairing, and with it approve cards and start agents. On any network you don't trust, or from elsewhere,
  use a VPN or T3 instead. Never open the port to the internet.
- **Other servers at the same address.** Browsers send a cookie to every port of an address. If the device opens
  another server on this computer at the same address, that server gets the pairing too.
- **Whoever holds the device.** There's no password. Remove a device you no longer have.
- **Someone who uses up your codes.** Anyone on the network can enter wrong ones, and five end the code. They get
  nothing by that, but you need a new one.

(who-reaches-agents)=
## Whose comments reach agents

Only comments from people with access to the project are given to agents, on cards and on merge requests.
The rest are left out, also those from bots without access. If `scripts/move_tracker.py` brought such comments along
from another tracker, they're in one comment of t3rig's account, which agents don't get either.

| Host | Who has access |
|---|---|
| GitLab | Members of the project with at least the Planner role, also through a group |
| GitHub | People who can write to the repository, also through a team or organisation |

If the board and the code are on two hosts, each has its own list. t3rig asks for it each time it reads
comments. If it can't be read, the poll fails and is tried again, and no agent gets a comment. GitHub
shows the list only to accounts that can write to the repository, so t3rig's must. On GitLab, t3rig's
account needs the Planner role or more as a member, or its own comments are left out too.
