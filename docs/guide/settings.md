# How do I make it faster, cheaper or more careful?

Open "Settings". How many cards run at once, which model does each job and how often work is reviewed are all there, and a
change counts from the next step that starts.

```{picture} settings
The page "Settings" with the number of cards worked on at once, the default workflow, the look of the pages, and four workflows with their steps and review rounds.
```

## Faster

- **Merge soon.** Usually, a finished card that waits for you is what holds up the next one.
- **Choose `small`** for what's tiny and exact. It skips the review.
- **Raise "Cards worked on at once".** It isn't always quicker: [why fewer can be faster](../ideas/places.md).

## Cheaper

Each step is an agent that uses your Claude or Codex account. To use less:

- **Give a role a smaller model.** A {term}`role` is a kind of work, such as `implement` or `review`. Each has its own "Model"
  and "Effort", which is how long it thinks. If they're empty, T3's defaults count.
- **Lower "Review rounds".** With 1, each check looks once, and what it finds is fixed but not looked at again. With 0, nobody
  reviews the work, and t3rig says so before you merge.
- **Write clearer cards.** Work that's done twice costs twice.

## More careful

- **Choose `careful`** for a card where a mistake would be costly. Another agent then also tries the result.
- **Raise "Review rounds"** to 2 or more. Each check looks again after a fix, up to that many times.
- **Give `review` a stronger model,** or more effort.

## Change what an agent does

"Edit" beside a role opens its instructions, in plain words. That's the place for "always answer in German" or "never touch the
prices". "Edit" beside a workflow shows it as a diagram, where you add steps, take them out and drag them into
another order.

```{picture} workflow
The page of the workflow "careful": a diagram with its three steps, dashed arrows from the checks back to the builder, and the roles that can be dragged in.
```

With "+ New role" and "+ New workflow" you make your own, such as a check that only reads your texts.

## Make it look the way you like

Under "Look" you choose one of seven quiet themes or your own main colour, light or dark, and the size of the text. "Board" can put what
needs you above the other columns. Once saved, it counts on all your devices.

## Good to know

- **Agents at work finish as they are.** Cards keep the steps they started with.
- **Changes are written into `tasks.yaml`.** Whether they go into git is up to you. Until then, "Go back" beside a changed setting undoes it.
- **How much agents may do** is there too, under a role's "May do". Read [what that means](safe.md) first.

**To look something up:** [every setting](../tasks.md#settings), [the look](../tasks.md#look), [roles and workflows](../tasks.md#roles-and-workflows) and
[review rounds](../tasks.md#reviews). **Why it works this way:** {doc}`../ideas/tasks`.
