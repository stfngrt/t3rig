# How do I check and approve a result?

Look at the merge request, and merge it if you're happy: that's your yes. If you aren't, say what should change, and the
same builder goes on.

```{picture} merge-requests
The page "Merge requests". The first one is ready for you, with the note that the builder changed something after the review. Another one is still being reviewed. Below are three that are merged and running.
```

A finished card waits in the column Approve. "Needs you" and "Merge requests" lead to its {term}`merge request`, on GitLab or
GitHub.

## Check it

1. **Read the result.** Open the card on the board. "Now" says what's different, with pictures if there are any, how the checks and the
   review ended, what was done about the findings and what's still open. "See the changes" leads to the code.
2. **See whether it's ready.** "Ready for you" means that your host allows the merge and that its automatic checks passed, or that there are none.
3. **See who looked at it.** "Review" says it, and the card's page has what each step said. Two notes mean that you should look closer:
   - "Nobody reviewed this": no other agent has looked at the work.
   - "Not checked again": the builder changed something after the review. Compare the fix with what the review found.

   After a no, it can also say that a check such as "try-it was skipped", with the reason: another check found that it
   [isn't needed again](../tasks.md#skipped-checks).
4. **Try it,** if it can be tried. No check knows what you had in mind.

## Say yes

Merge it on GitLab or GitHub. t3rig has no button for that, on purpose. It notices the merge within half a minute, runs
your project's command to bring the change into use, moves the card to Done and closes it.

## Say no

Write under "What should change", beside the board or on the card's page, and press "Send back with changes".

```{picture} approve
The page of the card "Let customers cancel an appointment" in Approve, with the box "What should change" and the button "Send back with changes". Below are what's different, the checks, the review, what's still open and the code, then the card's steps and decisions.
```

Or comment on the merge request, also on single lines, and move the card to Ready. The builder still knows its
work, and gets your comments. It changes the same merge request, the checks look again, unless their review rounds are set to 0, and the card comes back to you.
A later check, such as a long try-out, can be left out if [what changed doesn't matter to it](../tasks.md#skipped-checks).

To drop the work for good, close the card.

## While it waits

You don't have to hurry for the change's sake. If your main branch moves on and that gets in the way, t3rig sends the card
back to its builder once and then to you again. But a waiting card keeps its {term}`place`, so
[others may have to wait](../ideas/places.md).

## If bringing it into use fails

The card goes to Needs answer, with what the command said. The change stays merged, and nothing else goes live until this is settled.
Fix the cause, then press "Try again" on the card's page.

**To look something up:** [merge requests](../tasks.md#merge-requests) and [going live](../tasks.md#going-live).
**Why it works this way:** {doc}`../ideas/safety`.
