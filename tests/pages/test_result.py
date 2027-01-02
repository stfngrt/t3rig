"""What came of a card, at a glance: in the panel, on its page and once it has finished."""

from dataclasses import replace

import pytest

from t3rig.pages.done import LONG
from t3rig.pages.result import checks, parts
from t3rig.services import CODE_HOSTS
from t3rig.services.boards import BoardConfig, Check, MergeRequest
from t3rig.services.github import GITHUB_REQUESTS
from t3rig.store.finished import last_state
from t3rig.work.prompts import REPORT
from tests.pages.test_cards import Pages
from tests.pages.test_markdown import HOSTILE, TAGS, Seen
from tests.pages.test_merges import GITHUB, GITLAB, Host
from tests.pages.test_merges import checks as github_checks
from tests.work.test_merge_requests import (  # noqa: F401
    git,
    merge,
    replace_scheduler,
    reply,
    rig,
    worktree,
)

URL = "https://gitlab.example/mr/1"
PICTURE = "https://gitlab.com/-/project/1/uploads/0123456789abcdef0123456789abcdef/a.png"
REPORTED = f"""All done.

## What’s different
It's *green* now.

![The fence]({PICTURE})
![Elsewhere](https://evil.example/b.png)

## Findings
Two coats now.

### Still open
Not tried in rain.
T3RIG DONE"""


def built(rig, *said, **request):  # noqa: F811
    """The card goes through its build and review, which alternate in what they say."""
    path = worktree(rig)
    reply(rig, "Nothing to ask.\nT3RIG DONE")
    (path / "fence.txt").write_text("green\n")
    git(path, "add", ".")
    git(path, "commit", "-qm", "Paint")
    git(path, "push", "-q", "origin", "issue-1")
    sha = git(path, "rev-parse", "HEAD")
    about = {"title": "It", "branch": "issue-1", "opened": "2026-12-01T10:00:00Z"}
    about |= {"pipeline": "success", "mergeable": True, "size": (134, 9, 5)}
    about |= {"checks": (Check("lint", "passed"), Check("test", "passed"))}
    rig.board.requests["issue-1"] = MergeRequest("1", URL, "opened", sha, **about | request)
    rig.board.merge_requests = lambda: list(rig.board.requests.values())
    for text in said:
        reply(rig, text)
    pages = Pages(rig)
    pages.server.look_up()
    return pages


def panel(pages):
    html = pages.server.fragment("panel", "1")
    return html.partition('<section class="result">')[2].partition("</section>")[0]


def test_a_card_in_approve_shows_its_result(rig):  # noqa: F811
    first = REPORTED.replace("*green*", "red").replace("Two coats now.", "None")
    pages = built(rig, first, "Too red\nT3RIG CHANGES", REPORTED, "Fine.\nT3RIG DONE")
    assert pages.state() == "approve"
    for html in (panel(pages), pages.get().partition('class="result">')[2]):
        order = ["What’s different", "<em>green</em>", PICTURE, "All 2 passed: lint, test"]
        order += ["Sent it back once. What was done about it:", "Two coats now."]
        order += ["Still open", "Not tried in rain.", "+134", f'href="{URL}/changes"']
        places = [html.index(part) for part in order]
        assert places == sorted(places)
        assert "red" not in html.partition("</dl>")[0].replace("rendered", "")
        assert 'src="https://evil' not in html and "All done." not in html.partition("</dl>")[0]
        assert "T3RIG" not in html.partition("</dl>")[0]


def test_what_wasnt_reviewed_is_said(rig):  # noqa: F811
    flows = {k: replace(flow, reviews=1) for k, flow in rig.project.workflows.items()}
    rig.project = replace(rig.project, workflows=flows)
    pages = built(rig, REPORTED, "Too red\nT3RIG CHANGES", REPORTED)
    assert "<b>Not checked again: the builder changed something after review ran.</b>" in panel(
        pages
    )
    flows = {k: replace(flow, reviews=0) for k, flow in rig.project.workflows.items()}
    steps = rig.history.read(cards=["1"])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rig.history, "read", lambda **_: [s for s in steps if s["task"] != "review"])
        assert "<b>Nobody reviewed this.</b>" in panel(pages)


def test_a_finished_card_keeps_its_result_after_a_restart(rig):  # noqa: F811
    pages = built(rig, REPORTED, "Fine.\nT3RIG DONE")
    merge(rig)
    for _ in range(3):
        rig.tick()
    assert "1" not in rig.board.rows
    pages.server.step()
    assert "All 2 passed" not in pages.get()  # Nobody has said yet which commit was merged.
    request = rig.board.requests["issue-1"]
    rig.board.requests["issue-1"] = replace(request, state="merged", checks=(), pipeline=None)
    pages.server.look_up()
    for now in (pages, Pages(replace_scheduler(rig))):
        now.server.step()
        for html in (panel(now), now.get().partition('class="result">')[2]):
            assert "<em>green</em>" in html and "All 2 passed: lint, test" in html
            assert "Found nothing to fix" in html and "+134" in html
        whole = now.server.fragment("panel", "1")
        assert 'href="/cards/1">See what came of it' in whole and ">Title</h2>" in whole
        text = now.get()
        assert text.index('class="result"') < text.index("Steps")


def test_a_finished_card_shows_nothing_of_another_commit_or_merge_request(rig):  # noqa: F811
    pages = built(rig, REPORTED, "Fine.\nT3RIG DONE")
    merge(rig)
    for _ in range(3):
        rig.tick()
    was = rig.board.requests["issue-1"]
    ended = {"state": "merged", "sha": "f" * 40, "checks": (), "pipeline": None}
    later = replace(was, iid="2", url=f"{URL}2", state="opened", opened="2999-01-01T10:00:00Z")
    rig.board.requests |= {"issue-1": replace(was, **ended, size=(7, 1, 1)), "later": later}
    pages.server.look_up()
    pages.server.step()
    for html in (panel(pages), pages.get().partition('class="result">')[2]):
        assert "<dt>Checks" not in html and "+7" in html and "+134" not in html
        assert f'href="{URL}/changes"' in html and f"{URL}2/changes" not in html


def test_what_one_list_lacks_of_an_ended_request_comes_with_a_later_one(rig):  # noqa: F811
    pages = built(rig, REPORTED, "Ok\nT3RIG DONE", checks=(), pipeline="running", size=None)
    was = rig.board.requests["issue-1"]
    ended = replace(was, state="merged", pipeline=None)
    for now, pipeline, size in (
        (ended, "running", None),
        (replace(ended, pipeline="success", size=(7, 1, 1)), "success", [7, 1, 1]),
        (ended, "success", [7, 1, 1]),
    ):
        rig.board.requests["issue-1"] = now
        pages.server.look_up()
        state = last_state(rig.path, URL, True)
        assert (state["pipeline"], state["size"], state["checks"]) == (pipeline, size, [])


def test_github_lists_the_size_of_ended_requests_too():
    assert "additions deletions changedFiles" in GITHUB_REQUESTS.partition("fragment facts")[2]


def test_only_what_the_result_has_already_is_folded(rig):  # noqa: F811
    pages = built(rig, REPORTED, "A long look.\nT3RIG DONE")
    merge(rig)
    for _ in range(3):
        rig.tick()
    pages.server.step()
    html = pages.get()
    assert "What review said last" in html and "What the steps before said" in html
    last = html.partition('id="last"')[2].partition("Description")[0]
    assert "A long look." in last and "<details" not in last


@pytest.mark.parametrize("long", [False, True])
@pytest.mark.parametrize("heading", ["", "\n## What's different\nNew."])
def test_a_report_without_the_headings_shows_its_beginning(rig, long, heading):  # noqa: F811
    text = "I built it. " * (LONG // 10 if long else 1) + heading
    pages = built(rig, REPORTED, "Too red\nT3RIG CHANGES", f"{text}\nT3RIG DONE", "Ok\nT3RIG DONE")
    html = panel(pages)
    assert "I built it." in html and ("Show all of it" in html) == long
    # Nothing comes from the older report.
    assert "green" not in html and "Two coats" not in html and "Still open" not in html
    assert "Sent it back once." in html and "What’s different" not in html
    assert "What implement said last" in html and ("New." in html) == bool(heading)


def test_a_card_nobody_built_has_no_result(rig):  # noqa: F811
    rig.board.rows["1"] = replace(rig.board.rows["1"], state="done")
    assert 'class="result"' not in Pages(rig).server.fragment("panel", "1")


def test_nothing_in_a_report_acts_on_the_page(rig):  # noqa: F811
    report = f"## What's different\n{HOSTILE}\n\n## Findings\n{HOSTILE}\n\n## Still open\n{HOSTILE}"
    names = (Check("<script>x</script>", "passed"),)
    pages = built(rig, f"{report}\nT3RIG DONE", "Ok\nT3RIG DONE", checks=names)
    seen = Seen(panel(pages))
    assert seen.balanced
    extra = {"dl", "dt", "dd", "div", "b", "span", "section", "button"}
    assert {tag for tag, _ in seen.tags} <= TAGS | extra
    assert "<script" not in panel(pages)


def test_only_real_headings_count():
    report = "```\n## Findings\nno\n```\n> ## Still open\n\n# Whats different\n\n## FINDINGS:\na\n"
    report += "#### More\nb\n## Other\nc\n## Findings\nd"
    assert parts(report) == {"Findings": "a\n#### More\nb"}
    assert parts(REPORT).keys() == {"What's different", "Findings", "Still open"}


def test_the_builder_is_told_how_to_report(rig):  # noqa: F811
    built(rig, REPORTED, "Too red\nT3RIG CHANGES", REPORTED, "Fine.\nT3RIG DONE")
    steps = ["ready-check", "implement", "review", "implement", "review"]
    told = [REPORT in text for thread, text in rig.t3.sent if thread != "lead"]
    assert told == [step == "implement" for step in steps]


def test_a_picture_can_have_its_address_below_another_heading(rig):  # noqa: F811
    report = "## What's different\n![The fence][f]\n## Findings\nNone\n## Still open\nNo"
    report += f"\n\n[f]: {PICTURE}"
    pages = built(rig, f"{report}\nT3RIG DONE", "Ok\nT3RIG DONE")
    assert f'src="{PICTURE}"' in panel(pages) and "[f]" not in panel(pages)


@pytest.mark.parametrize(
    ("found", "pipeline", "over", "said", "good"),
    [
        ("lint:passed", "success", True, "1 passed: lint", True),
        ("lint:passed docs:skipped", "success", True, "1 skipped: docs. 1 passed: lint", True),
        ("lint:passed test:failed", "failed", True, "1 failed: test. 1 passed: lint", False),
        ("test:running", "running", False, "1 still running: test", False),
        ("test:running", "running", True, "Not known: they were still", False),
        ("x:unclear", "unclear", False, "1 ended otherwise: x", False),
        ("", "success", True, "The pipeline passed", True),
        ("", "failed", True, "The pipeline failed", False),
        ("", "running", True, "Not known: they were still", False),
        ("", None, False, "There are none", False),
    ],
)
def test_the_checks_in_words(found, pipeline, over, said, good):
    rows = [dict(zip(("name", "result"), x.split(":"), strict=True)) for x in found.split()]
    words, fine = checks({"checks": rows, "pipeline": pipeline}, over)
    assert words.startswith(said) and fine == good


def test_each_host_gives_what_it_has_of_the_checks(monkeypatch):
    commits = github_checks("SUCCESS", "SKIPPED", "FAILURE", None, "CANCELLED", more=True)
    nodes = commits["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"]
    for name, node in zip("abcde", nodes, strict=True):
        node["name"] = name
    nodes.append({"context": "old", "state": "PENDING"})
    (listed,) = Host(monkeypatch, "github", GITHUB | {"commits": commits}).adapter.merge_requests()
    results = ["passed", "skipped", "failed", "running", "unclear", "running", "unclear"]
    assert [check.result for check in listed.checks] == results
    assert [check.name for check in listed.checks][:6] == [*"abcde", "old"]
    (listed,) = Host(monkeypatch, "gitlab", GITLAB).adapter.merge_requests()
    assert listed.checks == () and listed.pipeline == "success"
    for kind, end in (("github", "/files"), ("gitlab", "/diffs")):
        code = CODE_HOSTS[kind].connect(BoardConfig(kind, "owner/code", {}))
        assert code.changes_url(URL) == URL + end
