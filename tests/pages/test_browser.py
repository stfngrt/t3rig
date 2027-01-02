"""The pages' own scripts, in a real browser, on a try-out from `tryout.py`: the real `t3rig` with
stand-ins for GitLab, GitHub and T3. How to get the browser: docs/development.md."""

import json
import os
import re
from itertools import product

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from t3rig.config.project import LOOK, load_project
from tests.helpers import tryout
from tests.helpers.test_tryout import MERGE, go, press  # noqa: F401
from tests.store.test_finished import many

pytestmark = pytest.mark.browser  # Left out of a plain `pytest`: they take a minute or two.
ROUND = """It's about the fence.

### Question 1: Which colour?
For: operator, only you know the taste
Recommended: Green. The logo has it.
Choices:
- Red: seen from afar
- Green: like the logo

### Question 2: How many posts?
For: operator, it costs money
Recommended: Ten. They hold in a storm.
Choices:
- Six
- Ten

### Question 3: Which brush?
For: lead
Recommended: Flat. Quicker.
Choices:
- Flat
- Round"""
INSTALL = "uv run playwright install --only-shell chromium"
expect.set_options(timeout=15_000)  # As long as for an action: a busy computer can be slow.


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
    # From the start: switching this on takes the browser a moment, and a request in that moment is
    # neither held nor seen. So a test can hold one with `page.route` right before it.
    page.route("**/no-such-page", lambda route: route.continue_())
    broken = []
    page.on("pageerror", lambda error: broken.append(str(error)))
    yield page
    context.close()
    assert not broken  # No script may fail, whatever the test looked at.


@pytest.fixture
def phone(browser):
    """A phone's browser: narrow, with a touch screen."""
    context = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
    context.set_default_timeout(15_000)
    page = context.new_page()
    broken = []
    page.on("pageerror", lambda error: broken.append(str(error)))
    yield page
    context.close()
    assert not broken


@pytest.fixture
def run(go):  # noqa: F811
    """Starts t3rig in a new try-out, and again after `halt`. Returns its address."""
    go("start", "one")
    return lambda: re.search(r"Pages: (\S+)/", go("t3rig", "one", "run"))[1]


@pytest.fixture
def asked(go, run):  # noqa: F811
    """The address of a t3rig whose card 1 asks three questions. The lead passed two on."""
    address = run()
    go("add", "one", "1", "--title", "Paint it", "--body", "Please.\n\n" * 80)
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", ROUND, "--line", "")
    go("wait", "one", "1", "Needs answer")
    for number in ("1", "2"):
        go("t3rig", "one", "pass-on", "1", number)
    return address


def question(page, title):
    return page.get_by_role("group", name=title)


def write(page):
    """Half an answer, with the cursor inside it."""
    colour = question(page, "Which colour?")
    colour.get_by_text("Something else").click()
    box = colour.get_by_label("Your answer")
    box.fill("Gren")
    box.evaluate("box => box.setSelectionRange(3, 3)")
    return box


def test_a_half_written_answer_stays_when_t3rig_restarts(go, run, asked, page):  # noqa: F811
    page.goto(f"{asked}/cards/1")
    box = write(page)
    page.evaluate("""() => {
      window.locked = false;
      const look = () => { window.locked ||= document.querySelector("textarea")?.readOnly; };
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

    # The tracker still fails. That doesn't stop an answer: t3rig keeps it, and posts it later.
    page.get_by_role("button", name="Send 1 answer").click()
    expect(page.locator("[data-sent]")).to_contain_text("Sent 1 answer. 1 still open here.")
    question(page, "How many posts?").get_by_text("Ten").click()
    page.get_by_role("button", name="Send 1 answer").click()
    expect(page.locator("[data-sent]")).to_contain_text("Nothing is open here any more.")
    go("fail", "one", "glab", "0")
    page.get_by_text("With the lead: 1 question").click()
    question(page, "Which brush?").get_by_text("Flat").click()
    page.get_by_role("button", name="Send 1 answer").click()
    go("wait", "one", "1", "ready-check")
    assert "Green" in go("show", "one", "1", "--full")


def test_the_panel_keeps_an_answer_and_the_board_in_place(go, asked, page):  # noqa: F811
    page.goto(f"{asked}/board")
    title = page.locator(".card h3 a").first
    widths = "() => [...document.querySelectorAll('.column')].map(x => x.offsetWidth)"
    before = page.evaluate(widths)
    title.press("Enter")
    panel = page.locator(".panel")
    expect(panel.locator("fieldset").first).to_be_visible()
    assert page.evaluate(widths) == before
    assert page.url == f"{asked}/board?card=1"
    page.reload()
    expect(panel.locator("fieldset").first).to_be_visible()
    page.go_back()
    expect(panel).to_be_hidden()
    expect(title).to_be_focused()
    page.locator(".does a", has_text="Answer").click()
    panel.get_by_role("tab", name="Now").press("ArrowLeft")
    expect(panel.locator(".comments")).to_be_visible()
    panel.get_by_role("tab", name="Now").click()
    box = write(page)
    go("t3rig", "one", "pass-on", "1", "3")
    expect(question(page, "Which brush?")).to_be_visible()
    expect(box).to_have_value("Gren")
    expect(box).to_be_focused()
    page.keyboard.press("Escape")  # Playwright dismisses the confirmation.
    expect(panel).to_be_visible()
    page.keyboard.type("e")
    expect(box).to_have_value("Green")
    panel.get_by_role("button", name="Send 1 answer").click()
    expect(panel.locator("[data-sent]")).to_contain_text("Sent 1 answer")
    page.keyboard.press("Escape")
    expect(title).to_be_focused()
    expect(page.locator(".message")).to_have_count(0)


def test_the_panel_shows_what_a_card_needs_and_switches_while_sending(go, asked, page):  # noqa: F811
    go("add", "one", "2", "--title", "Plan it", "--label", "workflow::spec")
    go("wait", "one", "2", "spec")
    held = []
    page.goto(f"{asked}/board?card=1")
    panel = page.locator(".panel")
    panel.get_by_role("tab", name="Comments").click()
    expect(question(page, "Which colour?")).to_be_hidden()
    page.locator(".board .does a", has_text="Answer").click()
    question(page, "Which colour?").get_by_text("Green").click()

    # Another card shows while an answer is on its way.
    page.once("dialog", lambda dialog: dialog.accept())
    page.route("**/api/questions/answers", held.append)
    panel.get_by_role("button", name="Send 1 answer").click()
    page.locator('.card[data-id="2"] h3 a').click()
    expect(panel.get_by_role("heading", name="Plan it")).to_be_visible()
    held.pop().continue_()

    # The card that's open gets a spec to approve, which is shown.
    panel.get_by_role("tab", name="Comments").click()
    go("end", "one", "2", "## Intent\nA green fence")
    go("wait", "one", "2", "challenge")
    go("end", "one", "2", "Clear.")
    expect(panel.get_by_role("tab", name="The spec")).to_be_focused()
    expect(panel.get_by_text("A green fence")).to_be_visible()
    expect(page.locator(".message")).to_have_count(0)

    # Escape in a menu first takes its choice back, and then closes the panel.
    panel.locator(".dots").click()
    menu = panel.get_by_label("Move #2 to")
    menu.focus()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Escape")
    expect(panel).to_be_visible()
    menu.click()  # Opens its list.
    page.keyboard.press("Escape")
    expect(panel).to_be_visible()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    page.locator('.card[data-id="2"] h3 a').click()

    page.route("**/api/cards/2/answer", held.append)
    panel.get_by_role("button", name="Approve").click()
    page.locator('.card[data-id="1"] h3 a').click()
    expect(question(page, "How many posts?")).to_be_visible()
    held.pop().continue_()
    go("wait", "one", "2", "implement")


def test_the_open_card_shows_a_new_question_but_interrupts_no_writing(go, run, page):  # noqa: F811
    address = run()
    brush = "### Question 1: Which brush?" + ROUND.partition("### Question 3: Which brush?")[2]
    go("add", "one", "1", "--title", "Paint it")
    go("wait", "one", "1", "ready-check")
    page.goto(f"{address}/board?card=1")
    panel = page.locator(".panel")
    comments = panel.get_by_role("tab", name="Comments")
    comments.click()
    go("end", "one", "1", brush, "--line", "")
    go("wait", "one", "1", "Needs answer")
    expect(panel.locator(".pill")).to_have_text("Needs answer")
    expect(comments).to_have_attribute("aria-selected", "true")  # The lead has the question.
    go("t3rig", "one", "pass-on", "1", "1")
    expect(question(page, "Which brush?")).to_be_visible()
    expect(panel.get_by_role("tab", name="Now")).to_be_focused()

    # The lead answers the next one, and the operator writes what they'd say instead.
    question(page, "Which brush?").get_by_text("Flat").click()
    panel.get_by_role("button", name="Send 1 answer").click()
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", brush.replace("brush", "roller"), "--line", "")
    go("wait", "one", "1", "Needs answer")
    go("t3rig", "one", "answer", "1", "1", "--because", "docs/tools.md", "--accept")
    go("wait", "one", "1", "ready-check")
    comments.click()
    earlier = panel.locator("#in-comments details", has_text="I see it differently")
    earlier.first.locator("summary").first.click()
    earlier.get_by_text("I see it differently").first.click()
    box = panel.locator("#in-comments form[data-object] textarea")
    box.fill("Rather round")
    go("end", "one", "1", brush.replace("brush", "ladder"), "--line", "")
    go("wait", "one", "1", "Needs answer")
    go("t3rig", "one", "pass-on", "1", "1")
    expect(panel.locator(".need")).to_have_text("Its agent asks you 1 question")
    expect(box).to_be_focused()
    expect(box).to_have_value("Rather round")
    box.fill("")
    go("t3rig", "one", "decide", "Two coats", "--said", "two", "--because", "rain", "--card", "1")
    expect(question(page, "Which ladder?")).to_be_visible()


def test_the_keyboard_never_lands_under_the_panel(go, run, page):  # noqa: F811
    address = run()
    for number in ("1", "2"):
        go("add", "one", number, "--column", "none")
    go("move", "one", "2", "Done")
    page.set_viewport_size({"width": 1300, "height": 900})
    page.goto(f"{address}/board?card=1")
    expect(page.locator(".panel .tabs")).to_be_visible()
    page.locator('.card[data-id="1"] h3 a').focus()
    for _ in range(12):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement.closest('.card')?.dataset.id") == "2":
            break
    right = "document.activeElement.closest('.card').getBoundingClientRect().right"
    left = "document.querySelector('.panel').getBoundingClientRect().left"
    assert page.evaluate(
        f"document.activeElement.matches('[data-id=\"2\"] *') && {right} <= {left}"
    )


def test_a_message_in_use_stays_when_more_become_one(run, page):
    page.goto(f"{run()}/board")
    expect(page.locator("[data-notices]")).to_be_attached()

    def need(*cards):
        page.evaluate(
            """ids => {
              const list = document.querySelector("[data-notices]");
              list.replaceChildren(...ids.map((id) => {
                const item = document.createElement("span");
                Object.assign(item.dataset, { open: id, need: "Needs you" });
                item.textContent = `Card ${id}`;
                return item;
              }));
              list.parentElement.append(""); // As an update does.
            }""",
            [str(card) for card in cards],
        )

    message = page.locator(".message")
    need(1, 2, 3)
    expect(message).to_have_count(3)
    message.filter(has_text="Card 1").get_by_role("link").focus()
    message.filter(has_text="Card 2").hover()
    need(1, 2, 3, 4)
    expect(message).to_have_count(3)
    expect(message.last).to_contain_text("2 more need you")
    expect(message.filter(has_text="Card 1").get_by_role("link")).to_be_focused()
    page.mouse.move(0, 0)
    message.last.get_by_role("link").focus()
    need(1, 2, 3, 4, 5)
    expect(message).to_have_count(1)
    expect(message).to_contain_text("5 need you")
    expect(message.get_by_role("link")).to_be_focused()

    # What's opened or done doesn't count any more.
    page.evaluate(
        "id => document.dispatchEvent(new CustomEvent('card:opened', { detail: id }))", "3"
    )
    expect(message).to_contain_text("4 need you")
    need(1)
    expect(message).to_contain_text("1 needs you")


def test_the_bar_saves_once_and_only_new_needs_bring_a_message(go, run, page, tmp_path):  # noqa: F811
    address = run()
    go("add", "one", "1", "--column", "none")
    page.goto(f"{address}/board")
    card = page.locator(".card").first
    expect(card).to_be_visible()
    value = int(page.locator(".stepper output").inner_text())
    sent = []
    page.on(
        "request",
        lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/settings") else None,
    )
    more = page.locator('[data-step="1"]')
    with page.expect_response("**/api/settings") as saved:
        more.dblclick()
    assert saved.value.ok and sent == [
        {"changes": {"max_parallel": value + 2}, "seen": {"max_parallel": value}}
    ]
    assert load_project(tmp_path / "one/app/tasks.yaml").parallel == value + 2
    card.get_by_role("button", name="Move to Ready").click()
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", ROUND, "--line", "")
    go("wait", "one", "1", "Needs answer")
    go("t3rig", "one", "pass-on", "1", "1")
    expect(page.locator(".message")).to_have_count(1)
    page.locator(".message a").click()
    expect(question(page, "Which colour?")).to_be_visible()
    page.reload()
    expect(question(page, "Which colour?")).to_be_visible()
    expect(page.locator(".message")).to_have_count(0)
    go("t3rig", "one", "ask", typed=MERGE)
    expect(page.locator(".message")).to_contain_text("The lead asks you")
    expect(page.locator(".message a")).to_have_attribute("href", "/needs")
    go("close", "one", "1")
    expect(page.locator(".panel")).to_contain_text("isn’t on the board any more")
    page.goto(f"{address}/settings")
    expect(page.get_by_label("Cards worked on at once")).to_have_value(str(value + 2))


def test_the_bar_follows_changes_and_explains_a_refused_save(run, page, tmp_path):
    address = run()
    page.goto(f"{address}/board")
    output = page.locator(".stepper output")
    for value in (2, 1):
        assert page.evaluate(
            'async n => (await post("/api/settings", {changes:{max_parallel:n}})).ok', value
        )
        expect(output).to_have_text(str(value))
    expect(page.locator('[data-step="-1"]')).to_be_disabled()
    tasks = tmp_path / "one/app/tasks.yaml"
    tasks.write_text(tasks.read_text().replace("max_parallel: 1", "max_parallel: 5"))
    page.locator('[data-step="1"]').click()
    expect(page.locator(".board-status")).to_contain_text("max_parallel is 5 there")
    expect(output).to_have_text("1")
    assert load_project(tasks).parallel == 5


def test_the_links_to_the_questions_and_an_answer_that_isnt_sent_at_once(go, asked, page):  # noqa: F811
    page.goto(f"{asked}/board")
    page.locator(".card .dots").first.click()
    page.get_by_label("Move #1 to").select_option("Ready")
    page.get_by_role("link", name="Answer them on its page").click()
    expect(question(page, "Which colour?")).to_be_in_viewport()

    # The comments come last, as from a slow tracker: after other parts of the page have settled.
    page.goto("about:blank")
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

    # What's chosen stays when t3rig can't be reached.
    page.goto(f"{asked}/needs")
    box = write(page)
    page.route("**/api/questions/answers", lambda route: route.abort())
    page.get_by_role("button", name="Send 1 answer").click()
    expect(page.get_by_text("Can't reach t3rig, so it may not have been sent")).to_be_visible()
    expect(box).to_have_value("Gren")
    page.unroute("**/api/questions/answers")

    # An update waits while answers are sent.
    page.route("**/api/questions/answers", held.append)
    with page.expect_request("**/api/questions/answers"):
        page.get_by_role("button", name="Send 1 answer").click()
    for _ in range(500):  # The request is seen a moment before it's held.
        if len(held) < 2:
            page.wait_for_timeout(10)
    assert len(held) == 2, "the answers were sent, but the test didn't hold them"
    go("add", "one", "2", "--title", "Another", "--column", "Needs answer")
    go("wait", "one", "2", "Needs answer")
    held[1].continue_()
    expect(page.get_by_role("link", name="Another")).to_be_visible()
    expect(page.locator("[data-sent]")).to_have_text("Sent 1 answer. 1 still open here.")
    expect(question(page, "Which colour?").get_by_role("radio")).to_have_count(0)


def test_an_answer_thats_out_of_date_is_locked_until_its_question_is_back(go, asked, page):  # noqa: F811
    page.goto(f"{asked}/cards/1")
    box, send = write(page), page.get_by_role("button", name="Send 1 answer")
    go("label", "one", "1", "Done")  # In two columns, so nobody knows where it is.
    expect(box).not_to_be_editable()
    expect(send).to_be_hidden()
    expect(box).to_have_value("Gren")
    expect(page.get_by_text("it isn't asked any more")).to_be_visible()
    go("label", "one", "1", "Done", "--remove")
    expect(box).to_be_editable()
    expect(page.get_by_text("it isn't asked any more")).to_be_hidden()
    expect(box).to_have_value("Gren")
    send.click()
    expect(page.locator("[data-sent]")).to_contain_text("Sent 1 answer")


BY_LEAD = ("t3rig", "one", "answer", "1", "3", "--because", "docs/tools.md says so")


def test_questions_are_answered_one_by_one_on_a_phone(go, asked, phone):  # noqa: F811
    go(*BY_LEAD, typed="A round one")
    phone.goto(f"{asked}/needs")
    expect(phone.get_by_text("2 questions", exact=True)).to_be_visible()
    colour, posts = question(phone, "Which colour?"), question(phone, "How many posts?")
    expect(colour.get_by_role("radio").first).to_have_attribute("value", "Green")
    expect(colour.locator(".option").first).to_contain_text("recommended")
    expect(colour.locator(".option").first).to_contain_text("The logo has it.")
    # A finger's width. The page may update right now, so this waits, as `expect` does.
    phone.wait_for_function("document.querySelector('.option')?.offsetHeight >= 44")

    # Choose one and write something else for the other. The page updates meanwhile.
    phone.get_by_role("button", name="Take all recommendations").tap()
    expect(phone.get_by_role("button", name="Send 2 answers")).to_be_visible()
    colour.get_by_text("Something else").tap()
    colour.get_by_label("Your answer").fill("Blue, plea")
    go("add", "one", "2", "--title", "Another", "--column", "Needs answer")
    expect(phone.get_by_role("link", name="Another")).to_be_visible()
    phone.keyboard.type("se")
    expect(colour.get_by_label("Your answer")).to_have_value("Blue, please")
    expect(posts.get_by_role("radio", name="Ten")).to_be_checked()
    assert fits(phone)

    # Send only a part, and the rest after a reload.
    phone.reload()
    expect(phone.get_by_role("button", name="Send answers")).to_be_visible()  # A reload empties it.
    colour.get_by_text("Something else").tap()
    colour.get_by_label("Your answer").fill("Blue, please")
    expect(phone.get_by_text("1 is still open")).to_be_visible()
    phone.get_by_role("button", name="Send 1 answer").tap()
    expect(phone.locator("[data-sent]")).to_have_text("Sent 1 answer. 1 still open here.")
    expect(colour).to_have_count(0)
    phone.reload()
    expect(posts).to_be_visible()
    expect(colour).to_have_count(0)

    # The lead's answer can be contradicted. The other question stays open meanwhile.
    phone.get_by_text("The lead answered 1 other").tap()
    expect(phone.get_by_text("A round one").first).to_be_visible()
    phone.locator("details[open] summary", has_text="I see it differently").tap()
    phone.get_by_label("What you’d say instead").first.fill("A flat one!")
    go("add", "one", "3", "--title", "A third", "--column", "Needs answer")
    expect(phone.get_by_role("link", name="A third")).to_be_visible()
    expect(phone.get_by_label("What you’d say instead").first).to_have_value("A flat one!")
    phone.get_by_role("button", name="Send", exact=True).first.tap()
    expect(phone.get_by_text("You see it differently:").first).to_be_visible()
    posts.get_by_text("Six").tap()
    posts.get_by_role("button", name="Add a note").tap()
    posts.get_by_label("Your note").fill("Wood is dear.")
    assert fits(phone)
    phone.get_by_role("button", name="Send 1 answer").tap()
    go("wait", "one", "1", "ready-check")
    said = go("show", "one", "1", "--full")
    for text in ("Blue, please", "Six", "Wood is dear.", "A round one", "A flat one!"):
        assert text in said


def test_questions_are_answered_with_the_keyboard_alone(go, asked, page):  # noqa: F811
    go(*BY_LEAD, typed="A round one")
    page.goto(f"{asked}/cards/1")
    keys = page.keyboard

    def tab_to(target):
        for _ in range(60):
            if target.evaluate("target => target === document.activeElement"):
                return
            keys.press("Tab")
        pytest.fail(f"no way there: {target}")

    colour, posts = question(page, "Which colour?"), question(page, "How many posts?")
    tab_to(colour.get_by_role("radio").first)
    keys.press("Space")
    keys.press("ArrowDown")
    expect(colour.get_by_role("radio", name="Red")).to_be_checked()
    keys.press("ArrowDown")
    tab_to(colour.get_by_label("Your answer"))
    keys.type("Blue, plea")
    press(f"{asked}/", "pause")  # The page updates meanwhile.
    expect(page.get_by_role("button", name="Resume")).to_be_visible()
    press(f"{asked}/", "resume")
    expect(page.get_by_role("button", name="Resume")).to_be_hidden()
    keys.type("se")
    expect(colour.get_by_label("Your answer")).to_have_value("Blue, please")
    tab_to(page.get_by_role("button", name="Send 1 answer"))
    keys.press("Enter")
    expect(colour.get_by_role("radio")).to_have_count(0)
    expect(posts.get_by_role("radio").first).to_be_focused()  # Goes on at the next one.

    page.reload()
    tab_to(page.locator("summary", has_text="The lead answered 1 other"))
    keys.press("Enter")
    tab_to(page.locator("summary", has_text="I see it differently").first)
    keys.press("Enter")
    tab_to(page.get_by_label("What you’d say instead").first)
    keys.type("A flat one!")
    keys.press("Tab")
    keys.press("Enter")
    expect(page.get_by_text("You see it differently:").first).to_be_visible()

    page.reload()
    tab_to(posts.get_by_role("radio").first)
    keys.press("Space")
    keys.press("Tab")
    expect(posts.get_by_role("button", name="Add a note")).to_be_focused()
    keys.press("Enter")
    keys.type("They last.")
    tab_to(page.get_by_role("button", name="Send 1 answer"))
    keys.press("Enter")
    expect(page.locator("[data-sent]")).to_be_focused()
    go("wait", "one", "1", "ready-check")
    said = go("show", "one", "1", "--full")
    for text in ("Blue, please", "Ten", "They last.", "A flat one!"):
        assert text in said


def test_a_question_changed_or_answered_elsewhere_meanwhile(go, asked, page):  # noqa: F811
    page.goto(f"{asked}/needs")
    posts = question(page, "How many posts?")
    posts.get_by_text("Ten").click()
    write(page)
    change = ("t3rig", "one", "pass-on", "1")
    go(*change, "1", "--choice", "Red", "--choice", "Black: not the logo's")
    colour = question(page, "Which colour?")
    expect(colour.get_by_text("Black")).to_be_visible()
    expect(colour.get_by_text("This question has changed since you saw it")).to_be_visible()
    expect(colour.locator("input:checked")).to_have_count(0)
    expect(posts.get_by_role("radio", name="Ten")).to_be_checked()
    page.keyboard.type("e")  # The cursor stays too.
    expect(colour.get_by_role("textbox")).to_have_value("Green")
    go(*change, "2", typed="Wood is dear.")
    expect(posts.get_by_text("Wood is dear.")).to_be_visible()
    expect(posts.get_by_text("nothing is chosen any more")).to_be_visible()
    expect(posts.locator("input:checked")).to_have_count(0)
    expect(colour.get_by_role("textbox")).to_have_value("Green")
    colour.get_by_text("Something else").click()
    expect(colour.get_by_text("This question has changed")).to_be_hidden()

    said = ["--because", "in T3", "--said", "take the green", "--accept"]
    go("t3rig", "one", "answer", "1", "1", *said)
    expect(page.get_by_text("Answered meanwhile.")).to_be_visible()
    expect(colour.get_by_role("textbox")).not_to_be_editable()
    expect(colour.get_by_role("textbox")).to_have_value("Green")
    posts.get_by_text("Six").click()
    page.get_by_role("button", name="Send 1 answer").click()
    expect(page.locator("[data-sent]")).to_contain_text("Sent 1 answer")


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


# Finished cards.


@pytest.fixture
def finished(run, tmp_path):
    """The address of a t3rig with 120 finished cards. Only card 7 is about a boathouse."""
    address = run()
    [db] = (tmp_path / "one").rglob("*.db")
    many(db, 120)
    many(db, 7, "Card number {} " + "with-a-long-name-" * 9, body="A boathouse, please. " * 60)
    many(db, 6)
    return address


def test_a_finished_card_is_found_opened_and_the_list_is_as_it_was(finished, phone):
    phone.goto(f"{finished}/")
    phone.get_by_role("link", name="Done", exact=True).tap()
    expect(phone.locator("#count")).to_have_text("120 finished cards")
    phone.get_by_label("Search finished cards").press_sequentially("BOATHOUSE", delay=30)
    expect(phone.locator("#count")).to_have_text("1 of 120 finished cards")
    expect(phone.locator(".place mark").first).to_have_text("boathouse")
    phone.get_by_role("link", name="Card number 7").tap()
    expect(phone.locator(".outcome")).to_contain_text("Live")
    expect(phone.get_by_role("heading", name="Description")).to_be_visible()
    assert fits(phone)
    phone.go_back()
    expect(phone.get_by_label("Search finished cards")).to_have_value("BOATHOUSE")
    expect(phone.locator("#count")).to_have_text("1 of 120 finished cards")
    assert fits(phone)

    # Filters, more rows and the place on the page come back too.
    phone.get_by_label("Search finished cards").fill("")
    phone.get_by_label("Workflow").select_option("small")
    expect(phone.locator("#count")).to_have_text("60 of 120 finished cards")
    phone.get_by_role("link", name="Show 10 more").tap()
    titles = phone.locator(".rows .title")
    expect(titles).to_have_count(60)
    there = titles.nth(55)
    there.scroll_into_view_if_needed()
    place = phone.evaluate("scrollY")
    assert place > 1000
    there.tap()
    expect(phone.locator(".outcome")).to_be_visible()
    phone.go_back()
    expect(titles).to_have_count(60)
    expect(phone.get_by_label("Workflow")).to_have_value("workflow::small")
    phone.wait_for_function("place => Math.abs(scrollY - place) < 50", arg=place)
    phone.reload()
    expect(titles).to_have_count(60)


def test_finished_cards_work_with_the_keyboard_alone(finished, page):
    keys, count = page.keyboard, page.locator("#count")
    search, workflow = page.get_by_label("Search finished cards"), page.get_by_label("Workflow")
    titles = page.locator(".rows .title")

    def tab_to(target):
        for _ in range(150):  # Past two links in each of 50 rows.
            if target.evaluate("target => target === document.activeElement"):
                return
            keys.press("Tab")
        pytest.fail(f"no way there: {target}")

    page.goto(f"{finished}/done")
    keys.press("/")
    expect(search).to_be_focused()
    keys.type("nowhere")
    expect(page.get_by_text("No finished card has “nowhere”")).to_be_visible()
    tab_to(page.get_by_role("link", name="Clear the search"))
    keys.press("Enter")
    expect(count).to_have_text("120 finished cards")
    page.wait_for_load_state()  # The text is there before the script that "/" needs.
    keys.press("/")
    expect(search).to_be_focused()
    keys.type("number")  # In every title.
    tab_to(workflow)
    keys.type("small")
    expect(count).to_have_text("60 of 120 finished cards")

    # The list comes again while the keyboard is in it, as when a card finishes, or late.
    more, held = page.get_by_role("link", name="Show 10 more"), []
    page.route("**/done/list*", held.append)
    with page.expect_request("**/done/list*"):
        page.evaluate("htmx.trigger(document.querySelector('[data-find]'), 'refresh')")
    tab_to(more)
    more.evaluate("link => { window.old = link; }")
    held.pop().continue_()
    page.wait_for_function("!window.old.isConnected")
    expect(more).to_be_focused()
    page.unroute("**/done/list*")
    # A press while the list is loading does nothing, so wait until it's there.
    expect(page.locator(".htmx-request")).to_have_count(0)

    page.route("**/done/list*", held.append)
    with page.expect_request("**/done/list*"):
        keys.press("Enter")
    press(f"{finished}/", "pause")  # Another part of the page updates meanwhile.
    expect(page.get_by_role("button", name="Resume")).to_be_visible()
    held[0].continue_()
    expect(titles.nth(50)).to_be_focused()  # Goes on at the new rows.
    expect(titles).to_have_count(60)
    page.unroute("**/done/list*")

    keys.press("Enter")
    long = page.locator(".long").first
    folded = long.bounding_box()["height"]
    tab_to(long.get_by_role("button", name="Show all of it"))
    keys.press("Enter")
    expect(long.get_by_role("button", name="Fold it again")).to_be_focused()
    assert long.bounding_box()["height"] > folded
    page.go_back()  # The browser's own key for it doesn't reach a page under test.
    expect(titles).to_have_count(60)
    expect(count).to_have_text("60 of 120 finished cards")
    expect(search).to_have_value("number")
    expect(workflow).to_have_value("workflow::small")


def test_long_lists_and_long_titles(finished, phone, tmp_path):
    """The next part repeats no row when a card finishes meanwhile, and a long title leaves room for
    where its link leads."""
    phone.goto(f"{finished}/done")
    titles = phone.locator(".rows .title")
    expect(titles).to_have_count(50)
    titles.nth(45).scroll_into_view_if_needed()
    [db] = (tmp_path / "one").rglob("*.db")
    many(db, 1, title="Finished meanwhile")
    phone.get_by_role("link", name="Show 50 more").tap()
    expect(titles).to_have_count(100)
    assert len(set(titles.evaluate_all("all => all.map(row => row.id)"))) == 100

    phone.goto(f"{finished}/merge-requests")
    row = phone.locator(".rows li", has_text="Card number 7 with")
    row.scroll_into_view_if_needed()
    expect(row.locator(".cut")).to_be_visible()
    # Not only somewhere on the page: a cut-off text would lie outside its link.
    inside = """small => {
      const [own, link] = [small, small.closest("a")].map(it => it.getBoundingClientRect());
      return own.height > 0 && own.bottom <= link.bottom + 1 && own.right <= link.right + 1;
    }"""
    assert row.locator("small").evaluate(inside)
    assert fits(phone)


def test_an_open_list_follows_when_a_card_finishes(go, run, page):  # noqa: F811
    address = run()
    go("add", "one", "1", "--title", "Paint it", "--column", "none")
    go("add", "one", "2", "--title", "Build it", "--column", "none")
    page.goto(f"{address}/done")
    expect(page.get_by_text("No card has finished yet")).to_be_visible()
    # Only a card that a poll has seen open can finish. On a slow machine that takes a while.
    # `wait_for_function` can't wait for it: to that, an async function's promise is a yes.
    seen = """async () => {
      for (let i = 0; i < 600; i++) {
        if ((await (await fetch("/api/board")).text()).includes("Paint it")) return true;
        await new Promise((done) => setTimeout(done, 100));
      }
      return false;
    }"""
    assert page.evaluate(seen)
    go("close", "one", "1")
    # It counts as closed at the second poll without it, and polls take long there too.
    expect(page.get_by_role("link", name="Paint it")).to_be_visible(timeout=60_000)
    expect(page.locator("#count")).to_have_text("1 finished card")


def test_decisions_are_looked_up_corrected_and_replaced(go, asked, page):  # noqa: F811
    go("t3rig", "one", "answer", "1", "3", "--because", "docs/tools.md", "--accept")
    go("t3rig", "one", "decide", "Paint it gren", "--said", "paint it green")
    page.goto(f"{asked}/needs")
    page.get_by_role("link", name="Decisions", exact=True).click()
    rows, first, second = page.locator(".decision"), page.locator("#D1"), page.locator("#D2")
    expect(rows).to_have_count(2)
    page.wait_for_load_state()  # The rows are there before the script that filters them.
    page.get_by_text("Answered for me").click()
    expect(rows).to_have_count(1)
    assert page.url.endswith("/decisions?by=lead")
    page.get_by_text("All", exact=False).first.click()
    expect(rows).to_have_count(2)

    # What's open or being written stays while others are decided, and the list follows after that.
    first.locator("summary").first.click()
    first.get_by_text("I see it differently").click()
    first.get_by_role("textbox").fill("Round, plea")
    old = page.locator("[data-mark]").get_attribute("data-mark")
    go("t3rig", "one", "decide", "Two coats", "--said", "two coats")
    page.wait_for_function(
        "old => document.querySelector('[data-mark]').dataset.mark !== old", arg=old
    )
    expect(first.get_by_role("textbox")).to_have_value("Round, plea")
    first.get_by_role("textbox").fill("Round, please")
    first.get_by_role("button", name="Send").click()
    expect(first.get_by_role("status")).to_contain_text("Sent. It goes on the card")
    first.locator("summary").first.click()
    expect(rows).to_have_count(4)
    expect(page.locator("#D4")).to_contain_text("Round, please")
    expect(first).to_have_class(re.compile("replaced"))
    expect(page.locator("#count-me")).to_have_text("3")

    # What's written stays too when its row is folded, or when another one is removed.
    third = page.locator("#D3")
    third.locator("summary").first.click()
    third.get_by_text("Correct or remove").click()
    third.get_by_label("What was decided").fill("Three coats")
    third.locator("summary").first.click()
    old = page.locator("[data-mark]").get_attribute("data-mark")
    go("t3rig", "one", "decide", "Then dry it", "--said", "dry it")
    page.wait_for_function(
        "old => document.querySelector('[data-mark]').dataset.mark !== old", arg=old
    )
    second.locator("summary").first.click()
    second.get_by_text("Correct or remove").click()
    second.get_by_label("What was decided").fill("Paint it green")
    second.get_by_role("button", name="Save").click()
    expect(second.locator(".what")).to_have_text("Paint it green")
    expect(second.locator("summary").first).to_be_focused()
    second.get_by_text("Correct or remove").click()
    page.once("dialog", lambda dialog: dialog.dismiss())
    second.get_by_role("button", name="Remove D2").click()
    expect(rows).to_have_count(4)
    page.once("dialog", lambda dialog: dialog.accept())
    second.get_by_role("button", name="Remove D2").click()
    expect(rows).to_have_count(3)
    expect(third.get_by_label("What was decided")).to_have_value("Three coats")
    third.locator("summary").first.click()
    third.get_by_role("button", name="Save").click()
    expect(third.locator(".what")).to_have_text("Three coats")
    third.locator("summary").first.click()
    expect(rows).to_have_count(4)  # Now the list has followed: D5 is there.
    page.goto(f"{asked}/decisions/2")
    expect(page.get_by_text("D2 was removed")).to_be_visible()


# Paired devices. 127.0.0.2 stands for the network address: it needs pairing, as any other.


@pytest.fixture
def away(go):  # noqa: F811
    """The address for paired devices of a t3rig whose card 1 asks a question."""
    go("start", "one")
    local = re.search(r"Pages: (\S+)/", go("t3rig", "one", "run", "--host", "127.0.0.2"))[1]
    go("add", "one", "1", "--title", "Paint it")
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", "1. Which colour?", "--line", "")  # Not in t3rig's form.
    go("wait", "one", "1", "Needs answer")
    return local.replace("127.0.0.1", "127.0.0.2")


def pair(go, page):  # noqa: F811
    """Enter a new code on the page that shows the field for it."""
    code = re.search(r"\w{5}-\w{5}", go("t3rig", "one", "pair"))[0]
    page.get_by_label("Code").fill(code.lower())
    page.get_by_role("button", name="Pair").click()


def fits(page):
    """Whether nothing makes the whole page scroll sideways."""
    root = "document.scrollingElement"
    return page.evaluate(f"{root}.scrollWidth <= {root}.clientWidth")


def test_a_paired_phone_does_what_the_page_here_does(go, away, phone):  # noqa: F811
    phone.goto(f"{away}/cards/1#comments")
    expect(phone.get_by_text("Paint it")).to_have_count(0)
    phone.get_by_label("Code").fill("WRONG-WRONG")
    phone.get_by_role("button", name="Pair").tap()
    expect(phone.get_by_text("That isn't the code")).to_be_visible()
    assert fits(phone)
    pair(go, phone)
    expect(phone.get_by_role("heading", name="Paint it")).to_be_visible()  # What it asked for,
    assert phone.url == f"{away}/cards/1#comments"  # and the code isn't in the address.
    expect(phone.get_by_text("Which colour?").first).to_be_visible()
    phone.get_by_text("Something else").tap()
    phone.get_by_label("Your answer").fill("Green")
    phone.get_by_role("button", name="Send 1 answer").tap()
    expect(phone.locator("[data-sent]")).to_contain_text("Sent 1 answer")
    go("wait", "one", "1", "ready-check")

    go("add", "one", "2", "--title", "A shed " + "with-a-long-name-" * 9, "--column", "none")
    phone.goto(f"{away}/board")
    empty = phone.get_by_role("region", name="Done", exact=True)
    expect(empty).to_have_css("width", "36px")  # A strip, so the cards have the room.
    shed = phone.locator('.card[data-id="2"]')
    shed.locator("h3 a").tap()
    expect(phone.locator(".panel")).to_have_css("width", "390px")
    phone.locator(".panel .close").tap()
    shed.locator(".dots").tap()
    phone.get_by_label("Move #2 to").select_option("Ready")
    expect(phone.get_by_role("region", name="Ready", exact=True)).to_contain_text("A shed")
    go("wait", "one", "2", "Ready")

    phone.goto(f"{away}/settings")
    phone.get_by_label("Cards worked on at once").fill("3")
    phone.locator("form", has_text="Cards worked on").get_by_role("button", name="Save").tap()
    expect(phone.get_by_text("Not in git yet.")).to_be_visible()
    for path in (
        "/",
        "/board",
        "/needs",
        "/cards/1",
        "/settings",
        "/settings/role?name=implement",
        "/settings/role/new",
        "/settings/workflow?name=careful",
        "/settings/workflow/new",
        "/settings/changes",
        "/settings/tags",
        "/merge-requests",
        "/done",
        "/decisions",
        "/decisions/1",
        "/archive",
    ):
        phone.goto(f"{away}{path}")
        assert fits(phone), path


PICTURE = f"https://gitlab.com/-/project/1/uploads/{'ab' * 16}/"
PICTURES = f"""It's about the shed.

### Question 1: Which roof?
For: operator, only you know the taste
Recommended: Flat. Cheaper.
Choices:
- Flat
- Steep

![A flat roof]({PICTURE}wide.svg)

![A round roof]({PICTURE}tall.svg)

![A steep roof, seen from the garden]({PICTURE}gone.png)"""


def drawing(width, height):
    size = f'width="{width}" height="{height}"'
    shape = f'<rect {size} fill="#86b0f0"/><path d="M0 {height}L{width / 2} 0L{width} {height}z"/>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" {size}>{shape}</svg>'


def test_a_questions_pictures_are_shown_fit_and_open_in_full_size(go, run, page, phone):  # noqa: F811
    address = run()
    asked = []

    def gitlab(route):
        asked.append(route.request)
        sizes = {"wide.svg": (2400, 1600), "tall.svg": (1200, 2400)}
        if size := sizes.get(route.request.url.rpartition("/")[2]):
            route.fulfill(content_type="image/svg+xml", body=drawing(*size))
        else:
            route.fulfill(status=404, body="")

    go("add", "one", "1", "--title", "Build a shed")
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", PICTURES, "--line", "")
    go("wait", "one", "1", "Needs answer")
    go("t3rig", "one", "pass-on", "1", "1")
    for device in (page, phone):
        device.context.route("https://gitlab.com/**", gitlab)
        for path in ("/needs", "/cards/1"):
            device.goto(f"{address}{path}")
            # In one step, since an update can replace the page's parts between two.
            device.wait_for_function("""() => {
              const [shown, tall, gone] = document.querySelectorAll(".said img");
              if (!shown?.naturalWidth || !tall?.naturalWidth || !gone?.complete) return false;
              const text = shown.closest(".said");
              const { width, height } = shown.getBoundingClientRect();
              const link = gone.closest("a");
              return text.scrollHeight <= text.clientHeight  // All pictures are in sight.
                && height > 100 && height <= 288 && width <= innerWidth
                && Math.abs(width / height - 1.5) < 0.02
                && link.href.endsWith("gone.png") && link.getBoundingClientRect().height > 10;
            }""")
            # The one that's gone is still a link with its text.
            expect(device.get_by_role("link", name="A steep roof, seen").first).to_be_visible()
            assert fits(device)
    assert asked and not any("referer" in request.headers for request in asked)

    # An update of the page keeps the loaded picture, so the choices don't jump.
    page.goto(f"{address}/needs")
    page.evaluate("document.querySelector('.said img').kept = true")
    go("add", "one", "2", "--title", "Another", "--column", "none")
    go("t3rig", "one", "ask", typed=ROUND)
    expect(page.get_by_role("group", name="Which colour?")).to_be_visible()
    assert page.evaluate("document.querySelector('.said img').kept")
    question(page, "Which roof?").get_by_text("Something else").click()
    with page.context.expect_page() as opened:
        page.get_by_role("img", name="A flat roof").click()
    expect(opened.value).to_have_url(f"{PICTURE}wide.svg")
    expect(question(page, "Which roof?").get_by_label("Your answer")).to_be_visible()


def test_a_card_is_written_with_the_keyboard_alone_and_never_twice(go, run, page):  # noqa: F811
    address = run()
    page.goto(f"{address}/board")
    page.get_by_role("button", name="New card").press("Enter")
    assert page.url == f"{address}/board?new"
    title, text = page.get_by_label("Title"), page.get_by_label("What do you want, and why?")
    expect(title).to_be_focused()
    page.keyboard.press("Enter")  # It needs a title.
    expect(title).to_be_focused()
    page.keyboard.type("A green door")
    page.keyboard.press("Tab")
    page.keyboard.type("So people find it.\n\n/close")
    page.keyboard.press("Tab")
    flow = page.get_by_role("combobox", name="Workflow")
    expect(flow).to_be_focused()
    page.keyboard.type("build")
    expect(page.locator("[data-flow]")).to_have_text("implement, then review")

    page.keyboard.press("Escape")  # Playwright dismisses the confirmation.
    expect(text).to_have_value("So people find it.\n\n/close")
    go("fail", "one", "create", "1")
    page.get_by_role("button", name="Create in Ready").press("Enter")
    said = page.locator(".new-card output")
    expect(said).to_contain_text("Your text is still here.")
    expect(title).to_have_value("A green door")
    expect(text).to_have_value("So people find it.\n\n/close")
    go("fail", "one", "created", "1")  # The tracker has it, but says it failed.
    page.get_by_role("button", name="Create in Ready").press("Enter")
    expect(said).to_contain_text("never created twice")
    expect(page.locator(".card")).to_have_count(1)
    page.once("dialog", lambda dialog: dialog.accept())
    page.goto(f"{address}/board?new")  # Also when the panel starts anew.
    title.fill("A green door")
    text.fill("So people find it.\n\n/close")
    flow.select_option("workflow::build")
    page.get_by_role("button", name="Create in Ready").press("Enter")
    panel = page.locator(".panel")
    expect(panel.get_by_role("heading", name="A green door")).to_be_visible()
    assert page.url == f"{address}/board?card=1"
    go("wait", "one", "1", "implement")
    expect(page.locator(".card")).to_have_count(1)
    shown = go("show", "one", "1", "--full")
    assert "So people find it." in shown and "workflow::build" in shown
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()

    # What's typed is asked about before another card opens, and the address alone opens it too.
    page.goto(f"{address}/board?new")
    title.fill("Another")
    page.locator(".card h3 a").click()
    expect(title).to_have_value("Another")
    go("fail", "one", "labelling", "1")  # So it's created, but can't be moved.
    page.get_by_role("button", name="Create in Ready").click()
    expect(panel.get_by_role("heading", name="Another")).to_be_visible()
    expect(page.locator(".message")).to_contain_text("couldn't be moved to Ready")
    expect(page.get_by_role("region", name="Not started")).to_contain_text("Another")


def test_a_spec_goes_back_to_its_author_from_a_paired_phone(go, phone):  # noqa: F811
    go("start", "one")
    local = re.search(r"Pages: (\S+)/", go("t3rig", "one", "run", "--host", "127.0.0.2"))[1]
    go("add", "one", "1", "--title", "Plan it", "--label", "workflow::spec")
    go("wait", "one", "1", "spec")
    go("end", "one", "1", "## Summary\nA red shed.")
    go("wait", "one", "1", "challenge")
    go("end", "one", "1", "Looks right.")
    go("wait", "one", "1", "Needs answer")
    phone.goto(f"{local.replace('127.0.0.1', '127.0.0.2')}/board?card=1")
    pair(go, phone)
    box, send = phone.get_by_label("What should change"), "Send back with changes"
    for tab in ("Now", "Comments", "The spec"):
        phone.get_by_role("tab", name=tab).tap()
        expect(box).to_be_in_viewport()
    assert fits(phone)
    phone.get_by_role("button", name=send).tap()  # Nothing is written yet.
    expect(box).to_be_focused()
    box.fill("Make it green.")
    phone.locator(".panel").get_by_role("button", name="Approve").tap()
    expect(phone.locator(".message")).to_contain_text("Approving doesn’t send your text.")
    expect(box).to_have_value("Make it green.")
    phone.locator(".message button").first.tap()

    go("fail", "one", "labelling", "1")
    phone.get_by_role("button", name=send).tap()
    expect(phone.locator(".back output")).to_contain_text("Your text is still in the box")
    expect(box).to_have_value("Make it green.")
    phone.get_by_role("button", name=send).tap()
    go("wait", "one", "1", "spec")
    shown = go("show", "one", "1", "--full")
    assert shown.count("Make it green.") >= 1 and "implement" not in shown


def test_a_draft_stays_when_its_spec_cant_be_approved_any_more(go, run, page):  # noqa: F811
    address = run()
    go("add", "one", "1", "--title", "Plan it", "--label", "workflow::spec")
    go("wait", "one", "1", "spec")
    go("end", "one", "1", "## Summary\nA red shed.")
    go("wait", "one", "1", "challenge")
    go("end", "one", "1", "Looks right.")
    go("wait", "one", "1", "Needs answer")
    page.goto(f"{address}/cards/1")
    yes, box = page.get_by_role("button", name="Approve"), page.get_by_label("What should change")
    expect(yes).to_be_visible()
    box.fill("Gren")
    go("label", "one", "1", "workflow::spec")
    go("label", "one", "1", "--remove", "workflow::build")
    expect(yes).to_have_count(0)
    expect(box).to_have_value("Gren")
    expect(box).to_be_focused()
    go("label", "one", "1", "workflow::build")
    go("label", "one", "1", "--remove", "workflow::spec")
    expect(yes).to_be_visible()
    expect(box).to_have_value("Gren")


REPORT = """## What's different
The shed is {}.

![The shed]({}wide.svg)

## Findings
The door was too low. It's higher now.

## Still open
Not tried in the rain."""


def test_a_card_shows_its_result_also_when_it_finishes_while_open(go, run, page):  # noqa: F811
    page.route(
        "https://gitlab.com/**",
        lambda route: route.fulfill(body=drawing(1600, 400), content_type="image/svg+xml"),
    )
    address = run()
    go("add", "one", "1", "--title", "Paint it", "--label", "workflow::build")
    go("wait", "one", "1", "implement")
    go("push", "one", "1")
    go("end", "one", "1", REPORT.format("red", PICTURE))
    go("wait", "one", "1", "review")
    go("end", "one", "1", "The door is too low.", "--line", "T3RIG CHANGES")
    go("wait", "one", "1", "implement")
    go("push", "one", "1", "--file", "door.txt")
    go("end", "one", "1", REPORT.format("green", PICTURE))
    go("wait", "one", "1", "Approve")
    page.goto(f"{address}/board?card=1")
    result = page.locator(".panel .result")
    for part in (
        "The shed is green.",
        "All 2 passed: lint, test",
        "Sent it back once. What was done about it:",
        "It's higher now.",
        "Not checked again",
        "Not tried in the rain.",
        "2 files",  # The newest commit was listed: a merge before that leaves its checks unknown.
        "See the changes",
    ):
        expect(result).to_contain_text(part)
    expect(result).not_to_contain_text("red")
    expect(result.get_by_role("img", name="The shed")).to_be_visible()
    go("merge", "one", "1")
    away = page.locator(".panel").get_by_role("link", name="See what came of it")
    expect(away).to_be_visible()
    expect(result).to_contain_text("The shed is green.")
    expect(result).to_contain_text("All 2 passed: lint, test")
    expect(result).to_contain_text("2 files")
    away.click()
    expect(page).to_have_url(f"{address}/cards/1")
    expect(page.locator(".result")).to_contain_text("The shed is green.")
    go("halt", "one")
    assert run() == address
    page.reload()
    expect(page.locator(".result")).to_contain_text("All 2 passed: lint, test")


def test_the_lead_asks_to_merge_and_a_paired_phone_says_yes(go, phone):  # noqa: F811
    go("start", "one")
    local = re.search(r"Pages: (\S+)/", go("t3rig", "one", "run", "--host", "127.0.0.2"))[1]
    go("add", "one", "1", "--title", "Say hello", "--label", "workflow::build")
    go("wait", "one", "1", "implement")
    go("push", "one", "1")
    go("end", "one", "1", "Built it.")
    go("wait", "one", "1", "review")
    go("end", "one", "1", "Looks right.")
    go("wait", "one", "1", "Approve")
    phone.goto(f"{local.replace('127.0.0.1', '127.0.0.2')}/needs")
    pair(go, phone)
    expect(phone.get_by_role("link", name="open the merge request")).to_be_visible()
    said = go("t3rig", "one", "ask", "--card", "1", typed=MERGE)
    general = MERGE.replace("May I merge", "Without a card: may I read")
    alone = go("t3rig", "one", "ask", typed=general)
    merge = phone.get_by_role("group", name="May I merge")
    expect(merge.get_by_text("From the lead: it goes live.")).to_be_visible()
    expect(phone.get_by_text("Without a card: may I read")).to_be_visible()
    entry = phone.locator('[data-unit="1"]')  # With what else the card needs.
    expect(entry.get_by_role("link", name="open the merge request")).to_be_visible()
    expect(entry).to_contain_text("The lead asks you 1 question.")
    expect(phone.locator(".badge")).to_have_text("2")
    assert fits(phone)
    merge.get_by_text("Yes, merge it").tap()
    entry.get_by_role("button", name="Send 1 answer").tap()
    expect(phone.locator("[data-sent]")).to_contain_text("Sent 1 answer")
    expect(phone.locator(".badge")).to_have_text("2")  # Its merge request is still there.
    expect(merge).to_have_count(0)
    number = re.search(r"has the id (\d+)", said)[1]
    stored = go("t3rig", "one", "questions", "--id", number)
    device = re.search(r"Answered by the operator on (.+), 20", stored)[1]
    assert "> Yes, merge it" in stored and device == "Linux, Chrome"
    # What's chosen stays readable when its question is taken back.
    other = phone.get_by_role("group", name="Without a card")
    other.get_by_text("No, not yet").tap()
    go("t3rig", "one", "withdraw", re.search(r"has the id (\d+)", alone)[1])
    expect(other.get_by_text("or it isn't asked any more")).to_be_visible()
    expect(other.get_by_role("radio", name="No, not yet")).to_be_checked()
    expect(other.get_by_role("textbox")).to_be_hidden()  # Nothing was written.
    assert fits(phone)
    phone.goto(phone.url.replace("/needs", "/cards/1"))
    phone.get_by_text("From the lead, round 1").tap()
    expect(phone.get_by_text(f"You, on {device}")).to_be_visible()
    assert fits(phone)


def test_a_paired_device_opens_links_from_other_websites_until_its_removed(go, away, page):  # noqa: F811
    page.goto(away)
    pair(go, page)
    expect(page.get_by_role("link", name="Board")).to_be_visible()
    page.route("http://elsewhere.example/", lambda route: route.fulfill(
        content_type="text/html", body=f'<a href="{away}/cards/1#comments">The card</a>'
    ))  # fmt: skip
    answers = []
    page.on("response", lambda r: answers.append(r.status) if "/cards/1" in r.url else None)
    page.goto("http://elsewhere.example/")
    page.get_by_role("link", name="The card").click()
    expect(page.get_by_role("heading", name="Paint it")).to_be_visible()
    assert answers[:2] == [401, 200]  # The first came without the cookie.
    assert page.url == f"{away}/cards/1#comments"

    # Once it's removed, its open page asks for a code.
    here = page.context.browser.new_page()
    here.goto(away.replace("127.0.0.2", "127.0.0.1") + "/settings")
    here.get_by_role("button", name="Remove").click()
    expect(here.get_by_text("None yet.")).to_be_visible()
    here.close()
    expect(page.get_by_label("Code")).to_be_visible(timeout=5000)
    expect(page.get_by_text("Paint it")).to_have_count(0)


def test_a_setting_is_saved_in_tasks_yaml_survives_a_merge_and_goes_back(go, run, page, tmp_path):  # noqa: F811
    address, tasks = run(), tmp_path / "one" / "app" / "tasks.yaml"
    committed = tasks.read_text()
    page.goto(f"{address}/settings")
    cards = page.locator("form", has_text="Cards worked on")
    cards.get_by_label("Cards worked on at once").fill("3")
    cards.get_by_role("button", name="Save").click()
    expect(cards.get_by_text("Not in git yet. In git: 1")).to_be_visible()
    assert "max_parallel: 3" in tasks.read_text()

    # Someone changes the same setting in the file, while the page is open.
    tasks.write_text(tasks.read_text().replace("max_parallel: 3", "max_parallel: 5"))
    cards.get_by_label("Cards worked on at once").fill("4")
    cards.get_by_role("button", name="Save").click()
    expect(cards.get_by_text("max_parallel is 5 there")).to_be_visible()
    page.reload()
    expect(cards.get_by_text("tasks.yaml has another value: 5.")).to_be_visible()
    cards.get_by_role("button", name="Save").click()  # Without editing it.
    expect(cards.get_by_text("Nothing was changed")).to_be_visible()
    assert "max_parallel: 5" in tasks.read_text()
    page.get_by_role("button", name="Keep 3 for max_parallel").click()
    expect(cards.get_by_text("another value")).to_have_count(0)
    assert "max_parallel: 3" in tasks.read_text()
    tasks.write_text(tasks.read_text().replace("max_parallel: 3", "max_parallel: 4"))
    page.reload()
    page.get_by_role("button", name="Use 4 now for max_parallel").click()
    expect(cards.get_by_label("Cards worked on at once")).to_have_value("4")
    expect(cards.get_by_text("another value")).to_have_count(0)

    go("add", "one", "1", "--label", "workflow::small")
    go("wait", "one", "1", "implement")
    merged = committed.replace("Use it.", "Use it well.")
    go("push", "one", "1", "--file", "tasks.yaml", "--text", merged.rstrip())
    go("end", "one", "1", "Built it.")
    go("wait", "one", "1", "Approve")
    go("merge", "one", "1")
    go("wait", "one", "1", "closed")
    text = tasks.read_text()
    assert "max_parallel: 4" in text and "Use it well." in text

    page.reload()
    page.get_by_role("button", name="Go back to git's value for max_parallel").click()
    expect(cards.get_by_label("Cards worked on at once")).to_have_value("1")
    expect(page.get_by_text("Not in git yet")).to_have_count(0)
    assert tasks.read_text() == merged


# How the pages look.


def test_the_look_is_chosen_on_its_page_and_cards_are_dragged_in_the_band(go, run, page, tmp_path):  # noqa: F811
    address, tasks, root = run(), tmp_path / "one" / "app" / "tasks.yaml", page.locator("html")
    go("add", "one", "1", "--title", "Paint it", "--column", "none")
    page.goto(f"{address}/settings")
    look = page.locator("form[data-fresh=look]")
    save = look.get_by_role("button", name="Save", exact=True)
    look.get_by_role("combobox", name="Theme").select_option("plum")
    look.get_by_role("combobox", name="Main colour").select_option("own")
    look.get_by_label("My own main colour").fill("#7a1f3d")
    look.get_by_label("Light or dark").select_option("dark")
    look.get_by_label("Board").select_option("band")
    look.get_by_label("Text size").select_option("larger")
    save.click()
    chosen = {"data-theme": "plum", "data-own": "", "style": "--own: #7a1f3d", "data-mode": "dark"}
    for name, value in (chosen | {"data-text": "larger"}).items():
        expect(root).to_have_attribute(name, value)  # On this page at once.
    expect(look.get_by_text("Not in git yet. In git: harbour")).to_be_visible()
    text = tasks.read_text()
    assert all(
        x in text for x in ("theme: plum\n", "main_color: '#7a1f3d'\n", "text_size: larger\n")
    )
    look.get_by_role("combobox", name="Main colour").select_option("")
    save.click()
    expect(root).not_to_have_attribute("data-own", "")
    assert "main_color" not in tasks.read_text()

    go("halt", "one")
    assert run() == address
    page.goto(f"{address}/board")
    expect(root).to_have_attribute("data-theme", "plum")
    card = page.locator('.card[data-id="1"]')
    card.locator("h3 a").click()
    expect(page.locator(".panel .title")).to_be_visible()
    page.locator(".panel .dots").click()
    expect(page.locator(".panel select[name=move]")).to_be_visible()
    page.locator(".panel .close").click()
    for name in ("Needs answer", "Done"):  # Both are empty: one above in the band, one a strip.
        column = page.get_by_role("region", name=name, exact=True)
        card.drag_to(column, source_position={"x": 4, "y": 4})
        expect(column.locator(card)).to_be_visible()
        expect(card).not_to_have_attribute("aria-busy", "true")
        go("wait", "one", "1", name)


@pytest.mark.parametrize("text", ["normal", "larger"])
def test_the_menus_of_a_card_cover_none_of_its_text(go, asked, page, text):  # noqa: F811
    go("add", "one", "2", "--title", "Send a reminder the day before " * 3, "--column", "none")
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{asked}/board")
    page.evaluate("text => { document.documentElement.dataset.text = text; }", text)
    for id in ("1", "2"):
        card = page.locator(f'.card[data-id="{id}"]')
        card.locator(".dots").click()
        expect(card.locator(".controls")).to_be_visible()
        covered = card.evaluate("""card => {
          const menus = card.querySelector(".controls"), box = menus.getBoundingClientRect(), found = [];
          const texts = document.createTreeWalker(card, NodeFilter.SHOW_TEXT), range = new Range();
          while (texts.nextNode()) {
            if (menus.contains(texts.currentNode) || !texts.currentNode.data.trim()) continue;
            // A range includes even the title lines hidden by line-clamp.
            const title = texts.currentNode.parentElement.closest("h3 a");
            if (title && title.getBoundingClientRect().bottom <= box.top) continue;
            range.selectNodeContents(texts.currentNode);
            if ([...range.getClientRects()].some((x) =>
              x.left < box.right && x.right > box.left && x.top < box.bottom && x.bottom > box.top)) found.push(texts.currentNode.data);
          }
          return found;
        }""")  # noqa: E501
        assert not covered, id


def test_every_page_has_its_title_at_the_same_place(asked, page):
    def left(path):
        page.goto(f"{asked}{path}")
        return page.get_by_role("heading", level=1).bounding_box()["x"]

    paths = ["/merge-requests", "/done", "/settings", "/settings/tags"]
    paths += ["/settings/role?name=implement", "/settings/workflow?name=change"]
    assert {path: left(path) for path in paths} == dict.fromkeys(paths, left("/needs"))


def test_the_keyboard_skips_what_is_folded_away_until_it_is_opened(finished, page, tmp_path):
    [db] = (tmp_path / "one").rglob("*.db")
    many(db, 3, body="See [the plan](https://github.invalid/plan) for it.\n\n" * 40)
    page.goto(f"{finished}/cards/3")
    long = page.locator(".long", has=page.get_by_role("link", name="the plan"))
    button, links = long.get_by_role("button"), long.get_by_role("link", name="the plan")
    expect(button).to_have_attribute("aria-expanded", "false")
    expect(links.last).to_have_attribute("tabindex", "-1")
    links.first.focus()
    reached = 1
    while not button.evaluate("x => x === document.activeElement") and reached < 40:
        page.keyboard.press("Tab")
        reached += 1
    assert 2 < reached < 10  # The links that can be read, and then the button.
    expect(button).to_have_text("Show all of it")
    page.keyboard.press("Enter")
    expect(button).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Shift+Tab")
    expect(links.last).to_be_focused()


def test_no_page_is_wider_than_a_phone_and_no_text_scrolls_in_a_box(go, asked, phone, tmp_path):  # noqa: F811
    go("add", "one", "2", "--title", "one_long_name_" * 9, "--column", "Needs answer")
    go("wait", "one", "2", "Needs answer")
    phone.goto(asked)
    phone.get_by_role("button", name="Write today’s paper").tap()
    expect(phone.get_by_text("Writing today’s paper")).to_be_visible()
    story = {"kicker": "k", "headline": "h", "summary": "s", "body": "b", "about": ["#2"]}
    edition = {"stories": [story], "briefs": [], "risk": None, "next": None}
    writer = tryout.until(
        lambda: re.findall(r"(T\d+): [^\n]*aper[^\n]*running", go("show", "one")), 15
    )
    go("end", "one", writer[-1], f"```json\n{json.dumps(edition)}\n```")
    phone.get_by_role("link", name="Read the story").tap()
    expect(phone.get_by_role("heading", name="one_long_name")).to_be_visible()
    told = phone.url.removeprefix(asked)
    [db] = (tmp_path / "one").rglob("*.db")
    many(db, 7, "Card number {} " + "with-a-long-name-" * 9)
    go("t3rig", "one", "answer", "1", "3", "--because", "x" * 90, "--said", "x", "--accept")
    long = f"See https://github.invalid/{'long/' * 30}pull/7 about {'one_long_name_' * 9}"
    go("t3rig", "one", "decide", long, "--said", long, "--card", "2")
    paths = ["/", "/board", "/needs", "/cards/1", "/cards/7", "/cards/999", "/merge-requests"]
    paths += ["/decisions", "/decisions/1", "/decisions/2", "/cards/2"]
    paths += ["/done", "/archive", "/settings", "/settings/changes", "/settings/tags"]
    paths += ["/settings/role?name=implement", "/settings/workflow?name=change", told]
    for path in paths:
        phone.goto(f"{asked}{path}")
        if path == "/settings/tags":
            expect(phone.locator("form.tag").first).to_be_visible()
        picker = phone.get_by_label("My own main colour")
        if path == "/settings":
            phone.get_by_role("combobox", name="Main colour").select_option("own")
        for size in ("normal", "large", "larger"):
            phone.evaluate("size => { document.documentElement.dataset.text = size; }", size)
            assert fits(phone), (path, size)
            label = "parseFloat(getComputedStyle(document.querySelector('.rail a')).fontSize)"
            assert phone.evaluate(label) == {"normal": 12, "large": 13.5, "larger": 15}[size]
            assert path != "/settings" or picker.bounding_box()["width"] >= 40, size
        assert not phone.evaluate("""() => [...document.querySelectorAll(".said, .said *")]
          .some((x) => !x.matches("pre, table")
            && /auto|scroll/.test(getComputedStyle(x).overflowY))"""), path


# The lowest contrast of a text with what's behind it on this page, as the browser draws both.
CONTRAST = """() => {
  const pen = new OffscreenCanvas(1, 1).getContext("2d", { willReadFrequently: true }), known = {};
  const rgba = (color) => known[color] ??= (() => {
    pen.clearRect(0, 0, 1, 1);
    pen.fillStyle = color;
    pen.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data;
    return [r, g, b, a / 255];
  })();
  const over = ([r, g, b, a], under) => [r, g, b].map((x, i) => x * a + under[i] * (1 - a));
  const behind = (x) => {
    if (!x) return [255, 255, 255];
    const own = rgba(getComputedStyle(x).backgroundColor);
    return own[3] === 1 ? own.slice(0, 3) : over(own, behind(x.parentElement));
  };
  const light = (color) => color.map((x) => x / 255).map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4))
    .reduce((sum, x, i) => sum + x * [0.2126, 0.7152, 0.0722][i], 0);
  let worst = [99, ""];
  for (const x of document.querySelectorAll("body *")) {
    const text = [...x.childNodes].filter((y) => y.nodeType === 3).map((y) => y.data).join("").trim();
    if (!text || x.matches(":disabled, option, script") || !x.checkVisibility()) continue;
    const back = behind(x), [a, b] = [light(over(rgba(getComputedStyle(x).color), back)), light(back)];
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < worst[0]) worst = [ratio, `${x.tagName}.${x.className}: ${text.slice(0, 40)}`];
  }
  return worst;
}"""  # noqa: E501
TONES = "".join(f'<p class="kicker tone-{n}">Tone</p>' for n in range(4))
TONES += '<p class="needs-line"><a href="/">Needs</a></p><p class="risk">Risk</p>'


def test_every_theme_can_be_read_with_any_main_colour(go, asked, page, tmp_path):  # noqa: F811
    [db] = (tmp_path / "one").rglob("*.db")
    many(db, 7)
    go("t3rig", "one", "answer", "1", "3", "--because", "docs/tools.md", "--accept")
    for more in ([], ["--replaces", "D2"]):
        go("t3rig", "one", "decide", "Two coats", "--said", "two", "--because", "rain", *more)
    paths = ["/", "/board", "/needs", "/cards/1", "/cards/7", "/decisions", "/settings"]
    for path in [*paths, "/settings/workflow?name=change"]:
        page.goto(f"{asked}{path}")
        if path == "/board":
            page.locator(".card h3 a").first.click()
            expect(page.locator(".panel .round").first).to_be_visible()
        if "workflow" in path:
            expect(page.locator(".diagram .step").first).to_be_visible()
        if path == "/decisions":
            page.evaluate("document.querySelectorAll('details').forEach((x) => { x.open = true; })")
        if path == "/":
            page.evaluate(
                "more => document.querySelector('.sheet').insertAdjacentHTML('beforeend', more)",
                TONES,
            )
        for theme, mode in product(LOOK["theme"], ("light", "dark")):
            for own in ("", "#ffffe0", "#0a0014", "#ff0000", "#00ff00"):
                page.evaluate(
                    """([theme, mode, own]) => {
                      const root = document.documentElement;
                      Object.assign(root.dataset, { theme, mode });
                      root.toggleAttribute("data-own", !!own);
                      root.style.setProperty("--own", own);
                    }""",
                    [theme, mode, own],
                )
                ratio, where = page.evaluate(CONTRAST)
                assert ratio >= 4.5, (path, theme, mode, own, where)


LONG = "\n".join(f"{n}. Look at \"it\": {{{{ x }}}} #{n}\t'end'" for n in range(1, 201))


def drag(page, start, end):
    """Drag with a mouse, or on a phone with a finger, from the middle of one element to another."""
    from_, to = (
        (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        for box in (start.bounding_box(), end.bounding_box())
    )
    points = [(from_[0], from_[1] + (to[1] - from_[1]) * n / 8) for n in range(1, 9)]
    points.append((from_[0], to[1] + (5 if to[1] > from_[1] else -5)))  # Past its middle.
    if not page.evaluate("navigator.maxTouchPoints"):
        page.mouse.move(*from_)
        page.mouse.down()
        for point in points:
            page.mouse.move(*point)
        page.mouse.up()
        return
    session = page.context.new_cdp_session(page)

    def touch(kind, *points):
        points = [{"x": x, "y": y} for x, y in points]
        session.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    touch("touchStart", from_)
    for point in points:
        touch("touchMove", point)
    touch("touchEnd")


def steps_of(page):
    """The steps in a workflow's diagram, from top to bottom."""
    return page.locator(".react-flow__node-step")


def settled(page):
    """Wait until the diagram is in the middle again. It moves there just after a step came or went,
    so a place that was read before that is wrong."""
    page.wait_for_function("""() => {
      const box = (x) => document.querySelector(x).getBoundingClientRect();
      const all = box(".canvas"), first = box(".react-flow__node-start");
      const last = box(".react-flow__node-yes");
      const sliding = document.querySelector(".react-flow").getAnimations({ subtree: true }).length;
      return !sliding && Math.abs(first.top - all.top - (all.bottom - last.bottom)) < 2;
    }""")


def add_step(page, role, place, press=lambda button: button.click()):  # noqa: F811
    press(page.get_by_role("button", name=f"Add step {place}", exact=True))
    count = steps_of(page).count()
    press(page.locator(".menu").get_by_role("button", name=role, exact=True))
    expect(steps_of(page)).to_have_count(count + 1)
    settled(page)


@pytest.mark.parametrize("way", ["touch", "keyboard"])
def test_a_role_and_a_workflow_with_it_are_made_ordered_and_undone(  # noqa: PLR0915
    go,  # noqa: F811
    run,
    page,
    phone,
    tmp_path,
    way,
):
    address, tasks = run(), tmp_path / "one" / "app" / "tasks.yaml"
    before = tasks.read_bytes()
    page = phone if way == "touch" else page
    said, answers = [], []  # What was asked, and "no" for the next ones. After that it's yes.

    def answer(dialog):
        said.append(dialog.message)
        dialog.dismiss() if answers and answers.pop(0) == "no" else dialog.accept()

    page.on("dialog", answer)

    def press(button):
        if way == "touch":
            button.tap()
        else:
            button.press("Enter")

    page.goto(f"{address}/settings")
    press(page.get_by_role("link", name="+ New role"))
    page.get_by_label("Name").fill("polish")
    page.get_by_label("Instructions").fill(LONG)
    page.get_by_label("Provider").select_option("Codex")
    press(page.get_by_text("More:"))
    page.get_by_label("Sends work back to").select_option("implement")
    assert fits(page)
    press(page.get_by_role("button", name="Create"))
    expect(page.get_by_role("heading", name="polish")).to_be_visible()
    expect(page.get_by_text("Not in git yet. Used in: no workflow")).to_be_visible()
    expect(page.get_by_label("Instructions")).to_have_value(LONG)
    assert load_project(tasks).tasks["polish"].instructions.rstrip("\n") == LONG
    assert "task::polish" in go("labels", "one")

    press(page.get_by_role("link", name="< Settings"))
    press(page.get_by_role("link", name="+ New workflow"))
    page.get_by_label("Name").fill("shiny")
    for place, role in enumerate(("polish", "ready-check", "implement"), 1):
        add_step(page, role, place, press)
    steps = steps_of(page)
    expect(steps).to_contain_text(["polish", "ready-check", "implement"])
    expect(steps.first).to_contain_text("implement isn't an earlier step")
    press(page.get_by_role("button", name="Create"))
    expect(page.locator(".wrong")).to_contain_text("polish")  # Beside the diagram.
    expect(steps).to_have_count(3)  # Nothing is lost.

    if way == "keyboard":
        steps.first.press("ArrowDown")
        focused = page.locator(":focus")
        expect(focused).to_have_accessible_name(
            "Step 2: polish, check, but implement isn't an earlier step"
        )
        expect(page.locator("[data-moved]")).to_have_text("polish is now step 2 of 3")
        page.keyboard.press("ArrowDown")
        expect(focused).to_have_accessible_name("Step 3: polish, check, back to implement")
    else:
        steps.first.tap()
        for _ in range(2):
            page.get_by_role("button", name="Later").tap()
    expect(steps).to_contain_text(["ready-check", "implement", "polish"])
    expect(page.locator(".wrong")).to_have_count(0)  # It's edited, so that may be right now.
    expect(page.get_by_label("The workflow")).to_contain_text(
        "ready-check → implement → polish* · 1 review round"
    )
    assert fits(page)
    press(page.get_by_role("button", name="Create"))
    expect(page.get_by_role("heading", name="shiny", exact=True)).to_be_visible()
    assert not said
    assert load_project(tasks).workflows["shiny"].steps == ("ready-check", "implement", "polish")
    assert "workflow::shiny" in go("labels", "one")
    expect(page.get_by_text("Each check looks once.")).to_be_visible()

    # Changed again. Then the role goes, although the workflow has it, and both are taken back.
    if way == "keyboard":
        steps.first.press("Delete")
    else:
        steps.first.tap()
        page.get_by_role("button", name="Take out", exact=True).tap()
    expect(page.get_by_text("Not saved yet")).to_be_visible()
    press(page.get_by_role("button", name="Save"))
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    assert load_project(tasks).workflows["shiny"].steps == ("implement", "polish")
    page.goto(f"{address}/settings/role?name=polish")
    answers += ["yes", "no"]  # It isn't in git, and then what comes with it.
    press(page.get_by_role("button", name="Remove"))
    expect(page.locator(".actions .error")).to_contain_text("shiny loses this step")
    assert "polish" in load_project(tasks).tasks
    press(page.get_by_role("button", name="Remove"))
    expect(page.get_by_role("heading", name="Settings")).to_be_visible()
    assert load_project(tasks).workflows["shiny"].steps == ("implement",)
    page.goto(f"{address}/settings/changes")
    press(page.get_by_role("button", name="Go back: remove shiny"))
    expect(page.get_by_text("tasks.yaml says the same as the last commit")).to_be_visible()
    assert tasks.read_bytes() == before


def test_a_press_before_the_scripts_are_there_isnt_lost(go, run, page, tmp_path):  # noqa: F811
    """As on a slow connection: the page's own scripts come late. `early` is pressed as soon as the
    page is there, which is before any script with `defer` runs."""
    address, tasks = run(), tmp_path / "one" / "app" / "tasks.yaml"

    def opened(path, early):
        held = []
        page.add_init_script(f"""document.addEventListener("readystatechange", () => {{
          if (document.readyState === "interactive" && location.pathname === "{path}") {{ {early} }}
        }});""")
        own = re.compile(r"/static/(app|settings)\.js")
        page.route(own, held.append)
        with page.expect_request(own):
            response = page.goto(f"{address}{path}", wait_until="commit")
        response.finished()
        page.unroute(own)
        for route in held:
            route.continue_()

    opened(
        "/settings/role/new",
        """document.querySelector("[name=name]").value = "shiny";
        document.querySelector("[name=instructions]").value = "Shine.";
        document.querySelector(".save button").click();""",
    )
    expect(page.get_by_role("heading", name="shiny")).to_be_visible()
    assert load_project(tasks).tasks["shiny"].instructions.strip() == "Shine."

    go("sign-in", "one", "48")
    with page.expect_request("**/api/sign-in/renew"):  # This one is in app.js.
        opened("/settings", """document.querySelector("[data-renew]").click();""")


def test_a_workflow_is_edited_in_its_diagram_with_the_mouse(go, run, page, tmp_path):  # noqa: F811
    address, tasks = run(), tmp_path / "one" / "app" / "tasks.yaml"
    page.goto(f"{address}/settings/workflow/new")
    name = "long-" * 30 + "name"
    page.get_by_label("Name").fill(name)
    add_step(page, "implement", 1)
    add_step(page, "review", 2)
    steps = steps_of(page)
    steps.first.click()  # Waits until it's in its place.
    drag(page, steps.first, steps.nth(1))
    expect(steps).to_contain_text(["review", "implement"])
    page.get_by_role("button", name="Undo").click()
    expect(steps).to_contain_text(["implement", "review"])
    steps.first.click()
    page.keyboard.press("Delete")
    expect(steps).to_have_count(1)
    page.get_by_role("button", name="Undo").click()
    expect(steps).to_have_count(2)
    rounds = page.get_by_label("Review rounds")
    rounds.fill("")
    steps.nth(1).hover()
    page.get_by_role("button", name="Take out review").click()
    expect(rounds).to_be_hidden()  # So it blocks nothing.
    page.get_by_role("button", name="Create").click()
    expect(page.get_by_role("heading", name=name)).to_be_visible()

    # Undone, there's nothing to save. A changed way back goes with its check: others have it too.
    page.goto(f"{address}/settings/workflow?name=change")
    expect(steps).to_contain_text(["ready-check", "implement", "review"])
    said, undo = page.locator("form output"), page.get_by_role("button", name="Undo")
    steps.nth(2).click()
    page.get_by_label("Sends the card back to").select_option("ready-check")
    expect(page.get_by_text("so it also changes build, careful")).to_be_visible()
    way_back = page.locator("[data-returns-of=review]")
    expect(way_back).to_have_value("ready-check")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Take out", exact=True).click()
    expect(way_back).to_have_value("implement")
    expect(said).to_have_text("Not saved yet")
    undo.click()
    expect(way_back).to_have_value("ready-check")
    undo.click()
    expect(way_back).to_have_value("implement")
    expect(said).to_have_text("")

    # Two checks that send cards back to the same step: each arrow's tip can be dragged by itself.
    page.goto(f"{address}/settings/workflow?name=careful")
    tip = page.locator(".way-back .react-flow__edgeupdater-target")
    expect(tip).to_have_count(2)
    for check, role in enumerate(("review", "try-it")):
        settled(page)
        box, there = tip.nth(check).bounding_box(), steps.nth(0).bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(there["x"] + there["width"], there["y"] + 40, steps=8)
        page.mouse.up()
        expect(page.locator(f"[data-returns-of={role}]")).to_have_value("ready-check")
        undo.click()
        expect(said).to_have_text("")

    # A role from the side, another way back, and what follows, all in one save.
    page.goto(f"{address}/settings/workflow?name=change")
    expect(steps).to_have_count(3)
    page.locator(".chip", has_text="spec").drag_to(page.get_by_label("Add step 2", exact=True))
    expect(steps).to_contain_text(["ready-check", "spec", "implement", "review"])
    settled(page)
    box, there = tip.bounding_box(), steps.nth(1).bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(there["x"] + there["width"], there["y"] + there["height"] * 0.7, steps=8)
    page.mouse.up()
    expect(steps.nth(3)).to_contain_text("check, back to spec")
    page.get_by_label("After your yes").select_option("build")
    rounds.fill("2")
    asks = []
    page.once("dialog", lambda dialog: (asks.append(dialog.message), dialog.accept()))
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Saved", exact=True)).to_be_visible()
    saved = load_project(tasks)
    flow = saved.workflows["change"]
    assert flow.steps == ("ready-check", "spec", "implement", "review")
    assert (flow.reviews, flow.then, saved.tasks["review"].returns_to) == (2, "build", "spec")
    assert "the check review returns to spec" in asks[0]  # In the other workflows with it.
    expect(steps.nth(3)).to_contain_text("check, back to spec")  # Drawn anew from what's saved.
    rounds.fill("0")
    expect(steps.nth(3)).to_contain_text("doesn't run")

    page.goto(f"{address}/settings/tags")
    tag = page.locator("form", has=page.get_by_role("heading", name=f"workflow::{name}"))
    tag.get_by_label("Description").press_sequentially("x" * 300, delay=0)
    expect(tag.get_by_label("Description")).to_have_value("x" * 300)


def test_nothing_typed_is_lost_when_a_save_is_refused_or_another_part_is_saved(
    go,  # noqa: F811
    run,
    page,
    tmp_path,
):
    address, tasks = run(), tmp_path / "one" / "app" / "tasks.yaml"
    page.goto(f"{address}/settings")
    cards = page.locator("form", has_text="Cards worked on")
    roles = page.get_by_role("region", name="Role implement")
    at_once = cards.get_by_label("Cards worked on at once")

    # An error stands beside its field, and typing goes on from there.
    roles.get_by_label("Effort").fill("high")
    page.locator("form", has_text="New role").get_by_role("button", name="Save").click()
    wrong = roles.locator(".setting", has_text="Effort").locator(".error")
    expect(wrong).to_contain_text("model")
    expect(roles.get_by_label("Effort")).to_be_focused()
    expect(roles.get_by_label("Effort")).to_have_value("high")

    # Another part is saved, and this one keeps what isn't.
    at_once.fill("3")
    expect(cards.get_by_role("status")).to_have_text("Not saved yet")
    cards.get_by_role("button", name="Save").click()
    expect(cards.get_by_role("status")).to_have_text("Saved")
    expect(roles.get_by_label("Effort")).to_have_value("high")
    roles.get_by_label("Model").fill("claude-opus-5-5")
    page.locator("form", has_text="New role").get_by_role("button", name="Save").click()
    expect(roles.get_by_text("Not in git yet.")).to_have_count(2)
    assert load_project(tasks).tasks["implement"].effort == "high"

    # Without a connection.
    at_once.fill("4")
    page.route("**/api/settings", lambda route: route.abort())
    cards.get_by_role("button", name="Save").click()
    expect(cards.get_by_role("status")).to_contain_text("Not saved")
    expect(at_once).to_have_value("4")
    page.unroute("**/api/settings")

    # Leaving asks first.
    asked = []
    page.once("dialog", lambda dialog: (asked.append(dialog.type), dialog.dismiss()))
    page.get_by_role("link", name="Tags >").click()
    expect(at_once).to_have_value("4")
    assert asked == ["beforeunload"]
    cards.get_by_role("button", name="Save").click()
    expect(cards.get_by_role("status")).to_have_text("Saved")

    # No reviews at all are a value too.
    form = page.locator("form", has_text="Review rounds")
    rounds = form.get_by_role("region", name="Workflow change").get_by_label("Review rounds")
    rounds.fill("0")
    form.get_by_role("button", name="Save").click()
    expect(form.get_by_text("Not in git yet.")).to_be_visible()
    page.reload()
    expect(rounds).to_have_value("0")

    # A page that was open while the instructions changed can't undo that.
    page.goto(f"{address}/settings/role?name=implement")
    box = page.get_by_label("Instructions")
    box.fill("Build it.\nAnd paint it.")
    tasks.write_text(tasks.read_text().replace("Build it.", "Build it well."))
    page.get_by_role("button", name="Save").click()
    expect(page.locator(".wrong")).to_contain_text("tasks.yaml")
    expect(box).to_have_value("Build it.\nAnd paint it.")
    assert "Build it well." in tasks.read_text() and "paint" not in tasks.read_text()


def test_tags_are_created_and_changed_on_their_page(go, run, page):  # noqa: F811
    address = run()
    page.goto(f"{address}/settings/tags")
    page.get_by_role("button", name="Create workflow::change").click()
    tag = page.locator("form", has_text="workflow::change")
    expect(tag.get_by_label("Description")).to_be_visible()
    tag.get_by_label("Description").fill("Most changes")
    tag.get_by_label("Colour").fill("#112233")
    expect(tag.get_by_role("status")).to_have_text("Not saved yet")
    tag.get_by_role("button", name="Save").click()
    expect(tag.get_by_role("status")).to_have_text("Saved")
    assert "workflow::change #112233 Most changes" in go("labels", "one")
    go("fail", "one", "labels")
    tag.get_by_label("Description").fill("Nearly all changes")
    tag.get_by_role("button", name="Save").click()
    expect(tag.get_by_role("status")).to_contain_text("Not saved")
    expect(tag.get_by_label("Description")).to_have_value("Nearly all changes")
