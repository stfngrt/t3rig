# Cards, columns and Ready

A card's column says where the work is, and moving a card to Ready is both your yes and its place in the queue. There's no second
list anywhere that could say something else.

```{picture} board
The board. Card 13 is in Ready and says what it waits for. Card 12, "Let customers cancel an appointment", is in Needs answer, with two questions.
```

## What each column means

| Column | What's going on | Who moves the card on |
|---|---|---|
| Ready | You said yes. It waits for its turn | t3rig |
| In progress | An agent works on it | t3rig |
| In review | Another agent checks it | t3rig |
| Needs answer | It can't go on without an answer | You, or the lead |
| Approve | It's finished, and waits for your merge | You |
| Done | It's in use | |

A card in none of these is an idea. t3rig leaves it alone, so you can write down as many as you like.

## What happens to a card after Ready

t3rig takes the top card once there's room, and starts the first step of its {term}`workflow`. Each step ends in one of these ways:

- **Done:** on to the next step. After the last one, to Approve.
- **Something is wrong:** back to the builder, with what was found.
- **A question, or it's stuck:** to Needs answer.

The repair shop's card goes Ready, In progress, Needs answer, In progress, In review, back to In progress for a fix, then Approve
and Done.

## Why the board, and not a list in t3rig

- **It's the same card everywhere.** Move it in GitLab, on t3rig's page or on your phone.
- **Nothing can contradict it.** With a list of its own, t3rig could say something else than the board, and you'd have to find out which is right.
- **Your yes outlasts t3rig.** Stop it for a week, and Ready is still what it was.

t3rig does keep something of its own on your computer: which threads are at work, the open questions, the history and copies of finished
cards. Which cards there are, their order and your yes are only on the board.

## Why Ready is the yes and the queue in one

So one look shows what's approved and what comes next. If they were apart, you'd have to approve a card and then queue it, and could forget one of the two.

The other side: **whoever can move a card can approve it.** t3rig can't tell who it was. So give access to your project only to people who may
start work.

## Why a rough idea becomes a spec first

An agent knows only what's on the card. A sentence such as "sell used bikes" would leave it to invent the rest. In the workflow `spec`,
an agent asks you first and then writes the answers into the card's description, where the builder will read them. Comments get buried, and it
would be unclear which parts of a long discussion still hold. Your own text always stays below, so nobody can paraphrase it away.

**In practice:** {doc}`../guide/ask` and {doc}`../guide/finished`. **Next idea:** {doc}`tasks`.
