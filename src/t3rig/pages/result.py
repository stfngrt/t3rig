"""What came of a card, at a glance: what's different, its checks and review, what's still open and
its code. No service is asked and no agent writes anything for it. It comes from the builder's last
report, whose headings t3rig asks for (see `prompts.REPORT`), from t3rig's own records, and from
what `finished.py` keeps of the code host's list."""

import re
from collections import Counter
from typing import Any

from markdown_it import MarkdownIt

from t3rig.config.project import Project
from t3rig.pages.done import folded
from t3rig.store.finished import last_state
from t3rig.work.prompts import FINDINGS, OPEN, WHATS_DIFFERENT
from t3rig.work.scheduler import MAX_REPLY, Scheduler, planned, unreviewed

_PARSER = MarkdownIt("commonmark")
ENDING = re.compile(r"\n?T3RIG [A-Z]+[^\n]*\s*\Z")  # The line that ends a reply.
TIMES = {1: "once", 2: "twice"}


def _plain(heading: str) -> str:
    return heading.replace("’", "'").strip(" *_:").casefold()


PARTS = {_plain(x): x for x in (WHATS_DIFFERENT, FINDINGS, OPEN)}


def parts(report: str) -> dict[str, str]:
    """What the report has below each of `PARTS`, up to its next heading of that level or a higher
    one. A heading in a list, a quote or code doesn't count, and only the first of each does."""
    report, about = report.replace("\r\n", "\n"), {}
    lines, tokens = report.split("\n"), _PARSER.parse(report, about)
    # A link or a picture can have its address anywhere in the report, such as `[shed]: https://…`.
    named = "".join(
        f"[{name}]: <{to['href']}>\n" for name, to in about.get("references", {}).items()
    )
    headings = [
        (int(token.tag[1]), token.map, PARTS.get(_plain(tokens[i + 1].content)))
        for i, token in enumerate(tokens)
        if token.type == "heading_open" and token.level == 0
    ]
    found: dict[str, str] = {}
    for n, (level, (_, start), name) in enumerate(headings):
        if name and name not in found:
            after = (at[0] for to, at, other in headings[n + 1 :] if to <= level or other)
            part = "\n".join(lines[start : next(after, len(lines))]).strip()
            found[name] = f"{named}\n{part}" if named and part else part
    return found


def is_build(project: Project, step: dict[str, Any]) -> bool:
    """Whether the workflow's builder did this step, and no check or writer of a spec."""
    if planned(project, step):
        return False
    if facts := step.get("facts"):
        return step["task"] == facts["builder"] and not facts.get("check")
    flow = project.workflows.get((step["workflow"] or "").partition("::")[2])
    task = project.tasks.get(step["task"])
    alone = flow is None or flow.steps[project.builder(flow)] == step["task"]
    return alone and task is not None and not task.returns_to


def review(project: Project, steps: list[dict[str, Any]], choice: str) -> dict[str, Any]:
    """What the checks of this workflow said, in words: whether one sent the card `back`, and the
    notes of `unreviewed`."""
    note, skipped = unreviewed(project, steps, choice)
    sent: Counter[str] = Counter()
    for step in steps:
        facts, task = step.get("facts") or {}, project.tasks.get(step["task"])
        check = facts.get("check", bool(task and task.returns_to))
        if check and step["workflow"] == choice and step["result"] in {"done", "changes"}:
            sent[step["task"]] += step["result"] == "changes"
    said = {
        name: f"sent it back {TIMES.get(n, f'{n} times')}" if n else "found nothing to fix"
        for name, n in sent.items()
    }
    words = ", ".join(said.values() if len(said) == 1 else [f"{x} {y}" for x, y in said.items()])
    back = any(sent.values())
    if len(said) == 1:
        words = words.capitalize()
    return {"said": f"{words}." if back else words, "back": back, "note": note, "skipped": skipped}


def checks(state: dict[str, Any], over: bool) -> tuple[str, bool]:
    """How the merge request's checks ended, in words, and whether that's good. `over`: it isn't
    open any more, so what was running then isn't known."""
    found, pipeline = state["checks"], state["pipeline"]
    if over and (pipeline == "running" or any(x["result"] == "running" for x in found)):
        return "Not known: they were still running when t3rig last looked", False
    if not found:
        words = {None: "There are none", "success": "The pipeline passed"}
        words |= {"failed": "The pipeline failed", "running": "The pipeline is still running"}
        other = "t3rig can’t tell how the pipeline ended"
        return words.get(pipeline, other), pipeline == "success"
    names = {
        words: [x["name"] for x in found if x["result"] == result]
        for result, words in (
            ("failed", "failed"),
            ("running", "still running"),
            ("unclear", "ended otherwise"),
            ("skipped", "skipped"),
            ("passed", "passed"),
        )
    }
    told = [f"{len(x)} {words}: {', '.join(x)}" for words, x in names.items() if x]
    good = not (names["failed"] or names["still running"] or names["ended otherwise"])
    if len(names["passed"]) == len(found) > 1:
        told = [f"All {told[0]}"]
    return ". ".join(told), good


def of(
    scheduler: Scheduler, card_id: str, request: str | None, over: bool, merged: bool
) -> dict | None:
    """The result of a card, or None if nobody built anything. `request` is the link to its merge
    request, which was `merged`, and `over` as in `checks`."""
    steps = scheduler.history.read(cards=[card_id])
    built = next((s for s in reversed(steps) if is_build(scheduler.project, s)), None)
    if built is None:
        return None
    text = built["text"] or ""
    report = ENDING.sub("", text).strip()
    found = parts(report)
    different = found.get(WHATS_DIFFERENT)
    missing = "Its builder’s report doesn’t say."
    if len(text) >= MAX_REPLY:
        missing = "It isn’t known: the report was too long for t3rig to keep all of it."
    state = last_state(scheduler.path, request, merged) if request else None
    return {
        "by": built["task"],
        "ended": built["ended"],  # With `by`, which step it is.
        "different": different,
        "report": None if different else folded(report),  # Its beginning is shown instead.
        "findings": found.get(FINDINGS) if different else None,
        "open": (found.get(OPEN) or missing) if different else None,
        "review": review(scheduler.project, steps, built["workflow"]),
        "checks": checks(state, over) if state and state["checks"] is not None else None,
        "size": state["size"] if state else None,
        "changes": scheduler.code.changes_url(request) if request else None,
    }
