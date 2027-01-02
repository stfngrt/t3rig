"""Agents' texts as formatted Markdown. Nothing in them may act on a page."""

import re
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from t3rig.pages.app import create_app
from t3rig.pages.markdown import in_line, markdown
from t3rig.pages.page import BoardServer
from t3rig.services import uploads
from t3rig.services.boards import BoardConfig
from tests.pages.test_paper import TODAY, desk, finished, story, words, write  # noqa: F401
from tests.work.test_scheduler import reply, runner  # noqa: F401

REPLY = """## What I did

Some **bold** and `inline <code>`, see [the docs](https://example.org/docs).

- one
  - nested

| a | b |
| - | -: |
| 1 | 2 |

~~gone~~

```py
x = "<b>"
```
"""
HOSTILE = """<script>alert(1)</script>

<button data-approve hx-post="/api/pause">Go</button> and <img src="https://evil.example/a.png">

</p></div></details></article> <!-- a comment -->

[bad](javascript:alert(1)) [worse](JaVaScRiPt:alert(1)) [data](data:image/png;base64,AA)
[here](/api/pause)
<javascript:alert(1)> [other](//evil.example/x) [ref]

[ref]: vbscript:x

![a "picture"](https://evil.example/pic.png "t") [![badge](https://evil.example/b.png)](https://ok.example/)

<https://ok.example/"onmouseover="alert(1)> [q](https://ok.example/ '"><script>x</script>')

```js"onclick="x
</code></pre><script>still code</script>
"""
TAGS = set("h1 h2 h3 h4 h5 h6 p br hr em strong s code pre ul ol li a blockquote".split())
TAGS |= set("table thead tbody tr th td".split())
ATTRIBUTES = {"href", "title", "draggable", "class", "style", "start"}


class Seen(HTMLParser):
    """The tags of some HTML with their attributes, and whether each one was closed in order."""

    def __init__(self, html):
        super().__init__()
        self.tags, self.open, self.balanced = [], [], True
        self.feed(html)
        self.close()
        self.balanced = self.balanced and not self.open

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag not in ("br", "hr"):
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_endtag(self, tag):
        self.balanced = self.balanced and bool(self.open) and self.open.pop() == tag


def links(text):
    return [attrs["href"] for tag, attrs in Seen(markdown(text, 4)).tags if tag == "a"]


def test_a_reply_is_formatted():
    html = markdown(REPLY, 4)
    assert "<h4>What I did</h4>" in html and "<strong>bold</strong>" in html
    assert "<code>inline &lt;code&gt;</code>" in html and "<s>gone</s>" in html
    assert re.search(r"<li>one\s*<ul>\s*<li>nested</li>", html) and "<td>1</td>" in html
    assert '<pre><code class="language-py">x = &quot;&lt;b&gt;&quot;\n</code></pre>' in html
    assert links(REPLY) == ["https://example.org/docs"]
    assert "one<br />\ntwo" in markdown("one\ntwo", 4)


def test_nothing_in_a_text_acts():
    seen = Seen(markdown(HOSTILE, 4))
    assert seen.balanced and {tag for tag, _ in seen.tags} <= TAGS
    assert {name for _, attrs in seen.tags for name in attrs} <= ATTRIBUTES
    found = [attrs["href"] for tag, attrs in seen.tags if tag == "a"]
    assert found and all(re.match("https?://", href) for href in found)
    assert "&lt;script&gt;alert(1)" in markdown(HOSTILE, 4)


def test_other_links_stay_text():
    for href in ("javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "page.md"):
        assert links(f"[a]({href}) {href}") == []
        assert f"[a]({href})" in markdown(f"[a]({href})", 4)
    assert links("[a]() [b](<>) ![c]()") == []


def test_an_image_is_a_link_to_it():
    html = markdown("![a <b>](https://example.org/a.png)", 4)
    assert "<img" not in html and ">a &lt;b&gt;</a>" in html
    assert links("![a](https://example.org/a.png)") == ["https://example.org/a.png"]
    assert ">https://example.org/a.png</a>" in markdown("![](https://example.org/a.png)", 4)
    # A link can't be inside a link.
    assert links("[![a](https://b.example/c.png)](https://d.example)") == ["https://d.example"]


HASH = "0123456789abcdef" * 2
UPLOAD = f"https://gitlab.com/-/project/12/uploads/{HASH}/a.png"
ASSET = "https://github.com/user-attachments/assets/0f1e2d3c-aaaa-bbbb-cccc-0123456789ab"
PLACES = uploads(BoardConfig("gitlab", "o/r", {}), BoardConfig("github", "o/r", {}))


def test_an_upload_to_the_projects_own_services_is_shown():
    named = f"https://gitlab.com/group/sub/app/uploads/{HASH}/%C3%BCber-1.png"
    for address in (UPLOAD, named, ASSET):
        link, image = Seen(markdown(f"![What it shows]({address})", 4, PLACES)).tags[1:]
        assert link[0] == "a" and link[1]["href"] == image[1]["src"] == address
        assert image[0] == "img" and image[1]["alt"] == "What it shows"
        assert image[1]["referrerpolicy"] == "no-referrer" and image[1]["loading"] == "lazy"
        assert "<img" not in in_line(f"![a]({address})")
    assert f'alt="{UPLOAD}"' in markdown(f"![]({UPLOAD})", 4, PLACES)
    # Inside a link, it's that link's.
    linked = Seen(markdown(f"[![a]({UPLOAD})](https://d.example)", 4, PLACES))
    assert linked.balanced and [tag for tag, _ in linked.tags] == ["p", "a", "img"]
    # Another host in the settings is the only one then.
    own = uploads(BoardConfig("gitlab", "o/r", {}, host="git.example.org:8443"), None)
    assert "<img" not in markdown(f"![a]({UPLOAD}) ![a]({ASSET})", 4, own)
    moved = UPLOAD.replace("gitlab.com", "git.example.org:8443")
    assert "<img" in markdown(f"![a]({moved})", 4, own)
    # A host named besides them shows its uploads too, by the same check, and none for the others.
    github, gitlab = BoardConfig("github", "o/r", {}), BoardConfig("gitlab", "", {})
    assert "<img" not in markdown(f"![a]({UPLOAD})", 4, uploads(github, github))
    more = uploads(github, github, gitlab)
    assert "<img" in markdown(f"![a]({UPLOAD})", 4, more)
    assert "<img" not in markdown(f"![a]({UPLOAD}?x=1) ![a]({moved})", 4, more)


def test_every_other_picture_stays_a_link():
    path = UPLOAD.removeprefix("https://gitlab.com")
    for address in (
        f"https://evil.example{path}",
        f"http://gitlab.com{path}",
        f"https://gitlab.com.example.org{path}",
        f"https://gitlab.com@example.org{path}",
        f"https://me@gitlab.com{path}",
        f"https://gitlab.com:8443{path}",
        f"https://github.com{path}",
        f"https://example.org\\@gitlab.com{path}",
        f"{UPLOAD}?text=secret",
        f"{UPLOAD}#x",
        f"{UPLOAD}/../../x",
        f"https://gitlab.com/-/project/12/uploads/{HASH}/..",
        f"https://gitlab.com/-/project/12/uploads/{HASH}/%2e%2e%2fx",
        f"https://gitlab.com/o/r/-/raw/main/uploads/{HASH}/a.png",
        "https://gitlab.com/o/r/-/raw/main/a.png",
        "https://github.com/o/r/raw/main/a.png",
        "https://github.com/user-attachments/assets/../../o/r",
        ASSET.replace("github.com", "gitlab.com"),
    ):
        html = markdown(f"![a]({address})", 4, PLACES)
        assert "<img" not in html and "<a href=" in html, address
    for address in ("data:image/png;base64,AA", f"//gitlab.com{path}", path):  # Not even links.
        assert Seen(markdown(f"![a]({address})", 4, PLACES)).tags == [("p", {})], address


def test_a_picture_brings_no_html_of_its_own():
    for text in (
        f'!["><script>x</script> onload="x]({UPLOAD} \'"><script>y</script> onerror="y\')',
        f'![a" onerror="x]({UPLOAD} "t")',
        f'![a]({UPLOAD}"onerror="x)',
        f'![a](<{UPLOAD}" onerror=x>)',
    ):
        seen = Seen(markdown(text, 4, PLACES))
        assert seen.balanced and {tag for tag, _ in seen.tags} <= {"p", "a", "img"}, text
        names = {name for _, attrs in seen.tags for name in attrs}
        allowed = {"href", "target", "rel", "draggable", "alt", "loading", "referrerpolicy", "src"}
        assert names <= allowed, text


def test_only_whole_addresses_become_links():
    assert links("See page.py, t3rig.dev, 127.0.0.1, me@example.org and //example.org/b") == []
    assert links("See https://example.org/a.") == ["https://example.org/a"]
    assert links("`https://example.org/a`") == []
    assert links("[write](mailto:me@example.org)") == ["mailto:me@example.org"]


def test_headings_start_below_the_one_above_them():
    html = markdown("## a\n\n### b\n\n# c\n\n###### d\n\ne\n-", 4)
    assert re.findall(r"<(h\d)>(\w)</\1>", html) == [
        ("h5", "a"),
        ("h6", "b"),
        ("h4", "c"),
        ("h6", "d"),
        ("h5", "e"),
    ]
    assert "<h3>a</h3>" in markdown("#### a", 3)


@pytest.mark.parametrize("place", ["board", "needs", "paper"])
def test_the_pages_format_texts_and_stay_whole(runner, desk, place):  # noqa: F811
    def page(text):
        if place == "paper":  # As stored, so this is also how a paper from before looks.
            finished(desk, "9", 1, text)
            write(desk, words(story()))
            server, path = BoardServer(desk, 30), f"/paper/{TODAY}/1"
        else:
            runner.tick()
            reply(runner, f"{text}\nT3RIG BLOCKED")
            runner.tick()
            server, path = BoardServer(runner, 30), f"/{place}"
            if place == "board":
                assert "Why it stopped" not in server.fragment("board")
                return server.fragment("panel", "1")
        return TestClient(create_app(server), base_url="http://127.0.0.1").get(path).text

    html = page(f"{REPLY}\n{HOSTILE}")
    below = "h3" if place == "needs" else "h4"
    assert f'<div class="said"><{below}>What I did</{below}>' in html
    assert "<strong>bold</strong>" in html
    said = html.partition('<div class="said">')[2]
    inside, _, after = said.partition("</div></details>" if place == "needs" else "</div>\n")
    assert Seen(inside).balanced and {tag for tag, _ in Seen(inside).tags} <= TAGS
    assert "still code" in inside
    assert ("in-comments" if place == "board" else "</main>") in after and "still code" not in after
    assert "<script>alert" not in html and "<button data-approve hx-post" not in html
