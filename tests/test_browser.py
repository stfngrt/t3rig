"""The pages' own scripts, in a real browser, on a try-out from `tryout.py`: the real `t3rig` with
stand-ins for GitLab, GitHub and T3. How to get the browser: docs/development.md."""

import os
import re

import pytest
from playwright.sync_api import Error, expect, sync_playwright
from test_finished import many
from test_tryout import go, press  # noqa: F401

pytestmark = pytest.mark.browser  # Left out of a plain `pytest`: they take about a minute.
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
    keys.press("/")
    keys.type("number")  # In every title.
    tab_to(workflow)
    keys.type("small")
    expect(count).to_have_text("60 of 120 finished cards")

    tab_to(page.get_by_role("link", name="Show 10 more"))
    held = []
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
    tab_to(page.locator("details.long summary").first)
    keys.press("Enter")
    expect(page.locator("details.long[open] .said").first).to_be_visible()
    page.go_back()  # The browser's own key for it doesn't reach a page under test.
    expect(titles).to_have_count(60)
    expect(count).to_have_text("60 of 120 finished cards")
    expect(search).to_have_value("number")
    expect(workflow).to_have_value("workflow::small")


def test_the_next_part_repeats_no_row_when_a_card_finishes_meanwhile(finished, page, tmp_path):
    page.goto(f"{finished}/done")
    titles = page.locator(".rows .title")
    expect(titles).to_have_count(50)
    titles.nth(45).scroll_into_view_if_needed()
    [db] = (tmp_path / "one").rglob("*.db")
    many(db, 1, title="Finished meanwhile")
    page.get_by_role("link", name="Show 50 more").click()
    expect(titles).to_have_count(100)
    assert len(set(titles.evaluate_all("all => all.map(row => row.id)"))) == 100


def test_a_long_title_leaves_room_for_where_its_link_leads(finished, phone):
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
    press(f"{address}/", "resume")  # So that t3rig has seen both.
    go("close", "one", "1")
    expect(page.get_by_role("link", name="Paint it")).to_be_visible()
    expect(page.locator("#count")).to_have_text("1 finished card")


# Paired devices. 127.0.0.2 stands for the network address: it needs pairing, as any other.


@pytest.fixture
def away(go):  # noqa: F811
    """The address for paired devices of a t3rig whose card 1 asks a question."""
    go("start", "one")
    local = re.search(r"Pages: (\S+)/", go("t3rig", "one", "run", "--host", "127.0.0.2"))[1]
    go("add", "one", "1", "--title", "Paint it")
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", "1. Which colour?", "--line", "")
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
    phone.get_by_label("Your answer").fill("Green")
    phone.get_by_role("button", name="Send answer").tap()
    expect(phone.locator("[data-sent]")).to_contain_text("Posted")
    go("wait", "one", "1", "ready-check")

    go("add", "one", "2", "--title", "A shed " + "with-a-long-name-" * 9, "--column", "none")
    phone.goto(f"{away}/board")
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
        "/merge-requests",
        "/done",
        "/archive",
    ):
        phone.goto(f"{away}{path}")
        assert fits(phone), path


def test_a_link_from_another_website_opens_on_a_paired_device(go, away, page):  # noqa: F811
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


def test_a_removed_devices_open_page_asks_for_a_code(go, away, page, phone):  # noqa: F811
    phone.goto(f"{away}/board")
    pair(go, phone)
    expect(phone.get_by_text("Paint it")).to_be_visible()
    page.goto(away.replace("127.0.0.2", "127.0.0.1") + "/settings")
    page.get_by_role("button", name="Remove").click()
    expect(page.get_by_text("None yet.")).to_be_visible()
    expect(phone.get_by_label("Code")).to_be_visible(timeout=5000)
    expect(phone.get_by_text("Paint it")).to_have_count(0)


def test_zero_reviews_are_saved_and_the_card_goes_to_approve_without_one(go, run, page):  # noqa: F811
    address = run()
    page.goto(f"{address}/settings")
    form = page.locator("form", has_text="Review rounds")
    expect(form).to_contain_text("small No checks")
    form.get_by_label("change", exact=True).fill("0")
    form.get_by_role("button", name="Save").click()
    expect(form.get_by_text("Not in git yet.")).to_be_visible()
    page.reload()
    expect(form.get_by_label("change", exact=True)).to_have_value("0")
    expect(form.get_by_label("careful", exact=True)).to_have_value("1")

    go("add", "one", "1", "--title", "Say hello", "--label", "workflow::change")
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", "Nothing to ask.")
    go("wait", "one", "1", "implement")
    go("push", "one", "1", "--file", "hello.txt", "--text", "hello")
    go("end", "one", "1", "Built it.")
    go("wait", "one", "1", "Approve")
    for path in ("needs", "merge-requests", "cards/1"):
        page.goto(f"{address}/{path}")
        expect(page.get_by_text("Nobody reviewed this.").first).to_be_visible()
    said = go("show", "one", "--full")
    assert "**Nobody reviewed this.**" in said and "now in Approve, at its merge request" in said
    assert "Nobody reviewed this. http" in said  # To the lead.
    assert "review started" not in said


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
