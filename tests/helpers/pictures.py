"""Make the pictures in the docs, from nothing: `uv run python tests/helpers/pictures.py`.

They show t3rig's own pages, in light and dark, on a throwaway project of `tryout.py` with made-up
cards. The project uses `examples/start.yaml`, so they show what the guide leads to. Look at each
one before you commit it. It takes about two minutes, and isn't part of the tests."""

import io
import json
import re
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import tryout
from playwright.sync_api import Browser, Page, sync_playwright

REPOSITORY = Path(__file__).resolve().parents[2]
PICTURES = REPOSITORY / "docs" / "_static" / "pictures"
NAME = "guide-pictures"
MARGIN = 10
MOST_BYTES = 3_000_000  # All of them together, since they're in git.
NETWORK = "127.0.0.2"  # Stands for this computer's address on the network.
WIDE, USUAL = 1500, 960  # For the board, whose columns then all fit, and for the other pages.
# Signs that the browser's fonts may not have, such as on a server. Without this they'd be boxes.
SIGNS = """() => {
  const paths = {"✓": "M2 9l4 4 8-10", "↩": "M6 3L2 7l4 4M2 7h8a3.5 3.5 0 0 1 0 7H7", "↗": "M3 13L13 3M5 3h8v8"};
  const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), found = [];
  while (texts.nextNode()) if (/[✓↩↗]/.test(texts.currentNode.data)) found.push(texts.currentNode);
  for (const text of found) {
    const span = document.createElement("span");
    span.innerHTML = text.data.replace(/[✓↩↗]/g, sign => `<svg viewBox="0 0 16 16"
      style="width:.8em;height:.8em;fill:none;stroke:currentColor;stroke-width:1.6"><path d="${paths[sign]}"/></svg>`);
    text.replaceWith(span);
  }
}"""  # noqa: E501
PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}

CANCEL = """\
Customers phone us to cancel an appointment, often while we have a bike on the stand. They should be
able to do it themselves.

**In my words:** "I want people to cancel online, so that the phone rings less."

**Done when**
- The confirmation mail has a link that cancels the appointment.
- The time is free again for others at once.
- We get a mail that says who cancelled and when.

**Not included:** moving an appointment to another day."""
ROUND = """\
I read the card and the booking page. Three things are left that would change the result.

### Question 1: How late can a customer still cancel?
For: operator, it decides how often a time stays empty
Recommended: Until the evening before. You plan the next day then.
Choices:
- Until the evening before: a time that gets free can still be booked by someone else
- Until 2 hours before: easier for customers, but the time mostly stays empty
- At any time: nobody phones, and nobody warns you

### Question 2: What happens to the deposit for a rental bike?
For: operator, it's about money
Recommended: Pay it back. The terms on the website promise that.
Choices:
- Pay it back: it happens by itself, with the cancellation
- Ask us first: you get a mail and decide each time

### Question 3: Does the page say "Cancel" or "Call off"?
For: lead
Recommended: Cancel
Choices:
- Cancel
- Call off"""
REPORT = """\
## What's different
{}

## Findings
{}

## Still open
{}"""
CANCELLED = (
    "The confirmation mail has a link that cancels the appointment, until the evening before. "
    "The time is free again at once, a deposit is paid back, and you get a mail that says who "
    "cancelled and when."
)
FOUND = "The link still works after the appointment, and then frees a time that's in the past."
EDITION = {
    "stories": [
        {
            "about": ["#12"],
            "kicker": "Appointments",
            "headline": "Customers can now cancel by themselves",
            "summary": "The confirmation mail has a link that cancels, until the evening before. "
            "The time is free again at once, and a deposit is paid back.",
            "body": "The review found that the link still worked after the appointment. That's "
            "fixed.",
        },
        {
            "about": ["#9"],
            "kicker": "Appointments",
            "headline": "A reminder goes out the day before",
            "summary": "Everyone with an appointment gets a short mail at noon.",
            "body": "It has the time, the address and what to bring.",
        },
        {
            "about": ["#8"],
            "kicker": "Website",
            "headline": "Holiday opening hours are on the front page",
            "summary": "They show from a week before, and go away by themselves.",
            "body": "The dates come from the shop's calendar.",
        },
    ],
    "briefs": [{"about": ["#7"], "text": "The phone number in the footer is right again."}],
    "risk": None,
    "next": "The price list for phones is being reviewed.",
}


def do(command: str, *args: str, typed: str = "") -> str:
    """One command of the try-out, as a tester types it."""
    before, sys.stdin = sys.stdin, io.StringIO(typed)
    try:
        said, code = tryout.carry_out(**vars(tryout.parser().parse_args([command, NAME, *args])))
    finally:
        sys.stdin = before
    if code:
        raise SystemExit(f"{command} {' '.join(args)}: {said}")
    return said


def tasks() -> str:
    """The guide's example, with more places so that there's more to see, and with the code host
    that the stand-ins have."""
    text = (REPOSITORY / "examples" / "start.yaml").read_text()
    more = "max_parallel: 4\ncode: {kind: github, repo: example/app}\ngo_live: {run: 'true'}\n"
    return f"{more}{text}"


def build(card: str, *checks: str) -> None:
    """A card's builder does its work, and these checks pass it."""
    do("wait", card, "implement")
    bring_up_to_date(card)
    do("push", card)
    do("end", card, REPORT.format("It does what the card asks.", "None", "Nothing"))
    for check in checks:
        do("wait", card, check)
        do("end", card, "It does what the card asks, and nothing else changed.")


def bring_up_to_date(card: str) -> None:
    tree = tryout.existing(NAME) / "worktrees" / f"issue-{card}"
    tryout.git(tree, "fetch", "-q", "origin")
    tryout.git(tree, "merge", "-q", "--no-edit", "origin/main")


class Camera:
    """Takes each picture in light and dark."""

    def __init__(self, browser: Browser, address: str) -> None:
        self.browser, self.address = browser, address

    def page(self, **options: Any) -> Page:
        page = self.browser.new_page(**options)
        page.set_default_timeout(10_000)
        return page

    def shoot(self, page: Page, name: str, parts: Sequence[str] = (), fit: int = 0) -> None:
        """Take what's on the page, or only the area that has these parts. `fit` makes the window
        as high as the page, so that nothing is cut off, and at least this high."""
        page.mouse.move(0, 0)
        width = page.viewport_size["width"]
        if fit:
            page.set_viewport_size({"width": width, "height": 400})
            high = page.evaluate("document.documentElement.scrollHeight")
            page.set_viewport_size({"width": width, "height": max(high, fit)})
        if page.evaluate("document.documentElement.scrollWidth") > width:
            raise SystemExit(f"{name} is wider than its window")
        if wrong := page.locator(".error:visible:not(:empty)").all_inner_texts():
            raise SystemExit(f"{name} shows an error: {wrong}")
        for theme in ("light", "dark"):
            page.emulate_media(color_scheme=theme)
            page.evaluate(SIGNS)
            boxes = [page.locator(part).first.bounding_box() for part in parts]
            path = PICTURES / f"{name}-{theme}.png"
            page.screenshot(path=path, clip=around(boxes) if boxes else None)

    def take(
        self,
        name: str,
        path: str,
        ready: str,
        width: int = USUAL,
        parts: Sequence[str] = (),
        first: Callable[[Page], None] = lambda page: None,
        high: int = 520,
    ) -> None:
        """Open a page, wait for what's `ready`, do something `first`, and take it."""
        page = self.page(viewport={"width": width, "height": 900})
        page.goto(f"{self.address}{path}")
        page.locator(ready).first.wait_for()
        first(page)
        self.shoot(page, name, parts, fit=high)
        page.close()

    def phone(self) -> None:
        """Pair a phone as the guide says, and open "Needs you" on it."""
        page, said = self.page(**PHONE), do("t3rig", "pair")
        page.goto(re.search(r"http://[^\s/]+", said)[0] + "/needs")
        self.shoot(page, "pair", ("h1", "form"))
        page.get_by_label("Code").fill(re.search(r"\n\n +(\S+)\n", said)[1])
        page.get_by_role("button", name="Pair").click()
        page.locator("fieldset").first.wait_for()
        page.wait_for_load_state()  # Which puts the page back to its top.
        page.locator("li", has=page.locator("fieldset")).first.evaluate("x => x.scrollIntoView()")
        self.shoot(page, "phone")
        page.close()


def around(boxes: list[dict[str, float]]) -> dict[str, float]:
    """The area that has all of these boxes, with a small margin."""
    left, top = (min(box[side] for box in boxes) - MARGIN for side in ("x", "y"))
    right = max(box["x"] + box["width"] for box in boxes) + MARGIN
    bottom = max(box["y"] + box["height"] for box in boxes) + MARGIN
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def day(camera: Camera) -> None:
    """A day at a bicycle repair shop's website, with a picture at each point of interest."""
    # What's finished already.
    do(
        "add",
        "7",
        "--title",
        "Correct the phone number in the footer",
        "--label",
        "workflow::small",
    )
    do("add", "8", "--title", "Show the opening hours for holidays")
    build("7")
    for card, title in (("8", None), ("9", "Send a reminder the day before")):
        if title:
            do("add", card, "--title", title)
        do("wait", card, "implement")
    do("wait", "7", "Approve")
    do("merge", "7")
    do("wait", "7", "closed")
    build("8", "review")
    do("wait", "8", "Approve")
    do("merge", "8")
    do("wait", "8", "closed")

    # A busy board. Card 12 is the one that the guide follows.
    build("9", "review")
    do("add", "10", "--title", "Make the price list readable on phones")
    build("10")
    do("add", "12", "--title", "Let customers cancel an appointment", "--body", CANCEL)
    do("wait", "12", "implement")
    settle()
    camera.take("card", "/cards/12", "main .said")
    do("end", "12", ROUND, "--line", "")
    do("wait", "12", "Needs answer")
    do("add", "11", "--title", "Let customers send a photo of the damage")
    do("wait", "11", "implement")
    do("add", "13", "--title", "Speed up the start page", "--label", "workflow::careful")
    do("add", "14", "--title", "Sell used bikes")
    do("t3rig", "answer", "12", "3", "--because", "docs/voice.md: use the shortest usual word",
       typed="Cancel")  # fmt: skip
    for number in ("1", "2"):
        do("t3rig", "pass-on", "12", number)
    do("wait", "9", "Approve")
    settle()
    columns = [f"[data-state={name}]" for name in ("ready", "approve")]
    camera.take("board", "/board", ".card", WIDE, columns)
    camera.take("new-card", "/board?new", ".new-card", WIDE, first=a_new_card, high=680)
    camera.take("needs-you", "/needs", "fieldset")
    camera.take("own-answer", "/needs", "fieldset", parts=["fieldset"], first=own_answer)
    camera.take("lead-answered", "/decisions?by=lead", ".decision", first=the_leads)
    camera.phone()

    # Its answers, its build, and a review that finds something.
    answer(camera)
    do("merge", "9")
    do("wait", "9", "closed")
    build("12")
    do("wait", "12", "review")
    do("end", "12", FOUND, "--line", "T3RIG CHANGES")
    do("wait", "12", "implement")
    do("push", "12")
    fixed = "The link stops working once the appointment has begun, and a test checks that."
    do("end", "12", REPORT.format(CANCELLED, fixed, "The mail wasn't tried in Outlook."))
    do("wait", "12", "Approve")
    settle()
    camera.take("merge-requests", "/merge-requests", ".merges h2")
    camera.take("approve", "/cards/12", "form.answer", parts=["header.top", ".facts"])

    # Settings, then the end of the day.
    forms = ["form[data-fresh=cards]", "form[data-fresh=workflows]"]
    camera.take("settings", "/settings", ".settings form", parts=forms)
    camera.take("workflow", "/settings/workflow?name=careful", ".react-flow__node-step", 1280)
    camera.take("role", "/settings/role?name=review", "form textarea")
    do("merge", "12")
    do("wait", "12", "closed")
    paper(camera)
    settle()
    camera.take("done", "/done", ".rows li")
    camera.take("finished", "/cards/12", ".outcome", parts=["header.top", ".read"])
    do("t3rig", "pause")
    camera.take("paused", "/board", ".paused", parts=[".paused", ".bar"])


def settle() -> None:
    """Let the pages catch up: t3rig polls each second, and lists merge requests beside that."""
    time.sleep(2)


def a_new_card(page: Page) -> None:
    page.get_by_label("Title").fill("Rent out bikes by the hour")
    page.get_by_label("What do you want, and why?").fill(
        "Tourists ask for a bike for an hour or two, and we only rent by the day.\n\n"
        "Done when the booking form offers hours, with a price for each.\n\n"
        "Not included: a deposit for it."
    )


def own_answer(page: Page) -> None:
    page.get_by_text("Something else").first.click()
    page.get_by_label("Your answer").first.fill("Until noon the day before. I order parts then.")


def the_leads(page: Page) -> None:
    page.locator(".decision summary").first.click()
    page.get_by_text("I see it differently").click()


def answer(camera: Camera) -> None:
    page = camera.page()
    page.goto(f"{camera.address}/needs")
    page.get_by_role("button", name="Take all recommendations").click()
    page.get_by_role("button", name="Send 2 answers").click()
    page.locator("[data-sent]:not(:empty)").wait_for()
    page.close()


def paper(camera: Camera) -> None:
    page = camera.page()
    page.goto(camera.address)
    page.get_by_role("button", name="Write today’s paper").click()
    page.get_by_text("Writing today’s paper").wait_for()

    def writer() -> list[str]:
        return re.findall(r"(T\d+): [^\n]*aper[^\n]*running", do("show"))

    thread = tryout.until(writer, 15)
    do("end", thread[-1], f"```json\n{json.dumps(EDITION)}\n```")
    page.get_by_text("Customers can now cancel").first.wait_for()
    page.close()
    camera.take("paper", "/", ".sheet", 1240)


def main() -> int:
    PICTURES.mkdir(parents=True, exist_ok=True)
    for old in PICTURES.glob("*.png"):
        old.unlink()
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
        file = Path(folder) / "tasks.yaml"
        file.write_text(tasks())
        do("start", "--tasks", str(file))
        browser = playwright.chromium.launch()
        browser_version = browser.version
        try:
            do("t3rig", "setup")
            do("t3rig", "run", "--host", NETWORK)
            port = (tryout.existing(NAME) / "page.port").read_text()
            day(Camera(browser, f"http://127.0.0.1:{port}"))
        finally:
            browser.close()
            do("stop")
    sizes = {path.name: path.stat().st_size for path in sorted(PICTURES.glob("*.png"))}
    for name, size in sizes.items():
        print(f"{size / 1000:6.0f} KB  {name}")
    print(f"{sum(sizes.values()) / 1000:6.0f} KB  in all, with Chromium {browser_version}")
    if sum(sizes.values()) > MOST_BYTES:
        print(f"error: that's more than {MOST_BYTES / 1_000_000:g} MB", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
