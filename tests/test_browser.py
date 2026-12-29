"""The pages' own scripts, in a real browser, on a try-out from `tryout.py`: the real `t3rig` with
stand-ins for GitLab, GitHub and T3. How to get the browser: docs/development.md."""

import os
import re

import pytest
from playwright.sync_api import Error, expect, sync_playwright
from test_tryout import go, press  # noqa: F401

pytestmark = pytest.mark.browser  # Left out of a plain `pytest`: they take over half a minute.
INSTALL = "uv run playwright install --only-shell chromium"


@pytest.fixture(scope="module")  # Not for the session: other tests need an event loop of their own.
def browser():
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as error:
            if "Executable doesn't exist" not in str(error):
                raise
            missing = f"the pages' scripts aren't tested, since there's no browser: {INSTALL}"
            if os.environ.get("CI"):  # As in GitHub's checks, which mustn't pass without it.
                pytest.fail(missing)
            pytest.skip(missing)
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1900, "height": 900})  # All columns fit.
    context.set_default_timeout(15_000)
    page = context.new_page()
    broken = []
    page.on("pageerror", lambda error: broken.append(str(error)))
    yield page
    context.close()
    assert not broken  # No script may fail, whatever the test looked at.


@pytest.fixture
def run(go):  # noqa: F811
    """Starts t3rig in a new try-out, and again after `halt`. Returns its address."""
    go("start", "one")
    return lambda: re.search(r"Pages: (\S+)/", go("t3rig", "one", "run"))[1]


@pytest.fixture
def asked(go, run):  # noqa: F811
    """The address of a t3rig whose card 1 asks a question."""
    address = run()
    go("add", "one", "1", "--title", "Paint it", "--body", "Please.\n\n" * 80)
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", "1. Which colour?", "--line", "")
    go("wait", "one", "1", "Needs answer")
    return address


def write(page):
    """Half an answer, with the cursor inside it."""
    box = page.get_by_label("Your answer")
    box.fill("Gren")
    box.evaluate("box => box.setSelectionRange(3, 3)")
    return box


def test_a_half_written_answer_stays_when_the_page_updates(go, asked, page):  # noqa: F811
    page.goto(f"{asked}/needs")
    box = write(page)
    go("add", "one", "2", "--title", "Another", "--column", "Needs answer")
    expect(page.get_by_role("link", name="Another")).to_be_visible()
    page.keyboard.type("e")  # Goes where the cursor was.
    expect(box.first).to_have_value("Green")


def test_a_half_written_answer_stays_when_t3rig_restarts(go, run, asked, page):  # noqa: F811
    page.goto(f"{asked}/cards/1")
    box = write(page)
    page.evaluate("""() => {
      window.locked = false;
      const look = () => { window.locked ||= document.querySelector("textarea").readOnly; };
      const all = { subtree: true, childList: true, attributes: true };
      new MutationObserver(look).observe(document, all);
    }""")
    go("halt", "one")
    go("fail", "one", "glab", "10000")  # So t3rig doesn't know the board yet.
    assert run() == asked
    # Two updates after the restart: by the second, the page has all of the first.
    paused = page.get_by_role("button", name="Resume")
    press(f"{asked}/", "pause")
    expect(paused).to_be_visible()
    press(f"{asked}/", "resume")
    expect(paused).to_be_hidden()
    assert not page.evaluate("window.locked")
    page.keyboard.type("e")
    expect(box).to_have_value("Green")

    # The tracker still fails: the page says so, and keeps the text.
    page.get_by_role("button", name="Send answer").click()
    said = page.locator("form[data-answer] output")
    expect(said).to_contain_text("nothing was posted now. Your text is still in the box.")
    expect(box).to_have_value("Green")
    go("fail", "one", "glab", "0")
    page.get_by_role("button", name="Send answer").click()
    expect(page.locator("[data-sent]")).to_contain_text("Posted")
    assert "comment: Green" in go("show", "one", "1")


def test_an_answer_thats_out_of_date_is_locked_until_its_question_is_back(go, asked, page):  # noqa: F811
    page.goto(f"{asked}/cards/1")
    box, send = write(page), page.get_by_role("button", name="Send answer")
    go("label", "one", "1", "Done")  # In two columns, so nobody knows where it is.
    expect(box).not_to_be_editable()
    expect(send).to_be_disabled()
    expect(box).to_have_value("Gren")
    expect(page.get_by_text("This card has moved on")).to_be_visible()
    go("label", "one", "1", "Done", "--remove")
    expect(box).to_be_editable()
    expect(page.get_by_text("This card has moved on")).to_be_hidden()
    expect(box).to_have_value("Gren")
    send.click()
    expect(page.locator("[data-sent]")).to_contain_text("Posted")


def test_a_link_to_the_questions_scrolls_to_them(asked, page):
    # The comments come last, as from a slow tracker: after other parts of the page have settled.
    page.add_init_script(
        "document.addEventListener('htmx:afterSettle', () => { window.settled = true; })"
    )
    held = []
    page.route("**/cards/1/comments", held.append)
    page.goto(f"{asked}/cards/1#questions")
    page.wait_for_function("window.settled")
    expect(page.get_by_text("Asking the tracker for them")).not_to_be_in_viewport()
    held[0].continue_()
    expect(page.locator("#questions")).to_be_in_viewport()


def test_the_sign_in_is_renewed_once_and_a_failure_stays(go, run, page):  # noqa: F811
    address = run()
    go("sign-in", "one", "48")
    page.goto(f"{address}/needs")
    renew, said = page.get_by_role("button", name="Renew"), page.locator("[data-renewed]")
    go("fail", "one", "renewal")
    renew.click()
    expect(said).to_contain_text("Not renewed: ")
    reason = said.text_content()
    go("add", "one", "2", "--title", "Another", "--column", "Needs answer")
    expect(page.get_by_role("link", name="Another")).to_be_visible()  # The page has updated.
    expect(said).to_have_text(reason)

    sent = []
    page.on("request", lambda request: sent.append(request.url) if "renew" in request.url else None)
    renew.dblclick()
    expect(said).to_contain_text("The T3 sign-in now lasts until")
    expect(renew).to_be_hidden()
    assert len(sent) == 1


def test_a_card_is_dragged_and_goes_back_if_that_fails(go, run, page):  # noqa: F811
    address = run()
    go("add", "one", "1", "--title", "Paint it", "--column", "none")
    page.goto(f"{address}/board")
    card = page.locator('.card[data-id="1"]')
    corner = {"x": 4, "y": 4}  # Its middle has the menus, which don't drag.

    def column(name):
        return page.get_by_role("region", name=name, exact=True)

    expect(column("Not started").locator(card)).to_be_visible()
    failing = page.get_by_text("Can't update the board")  # This line moves the board, so wait.
    go("fail", "one", "glab", "10000")
    expect(failing).to_be_visible()
    card.drag_to(column("Done"), source_position=corner)
    expect(page.locator(".board-status")).to_contain_text("fails, as the tester asked")
    expect(column("Not started").locator(card)).to_be_visible()
    go("fail", "one", "glab", "0")
    expect(failing).to_be_hidden()
    card.drag_to(column("Done"), source_position=corner)
    expect(column("Done").locator(card)).to_be_visible()
    go("wait", "one", "1", "Done")
