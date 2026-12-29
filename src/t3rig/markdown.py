"""Agents' texts as formatted Markdown, for the pages.

The pages can move and approve cards, so nothing in a text may act on them: HTML is shown as text,
only web and mail addresses become links, and images aren't loaded."""

import re
from functools import lru_cache

from linkify_it import LinkifyIt
from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token
from markupsafe import Markup

LINKS = re.compile(r"https?://|mailto:", re.IGNORECASE)


class _Markdown(MarkdownIt):
    def validateLink(self, url: str) -> bool:
        return LINKS.match(url) is not None


def _fit_page(state: StateCore) -> None:
    """Put the headings below the page's own, and links in place of images."""
    headings = [t for t in state.tokens if t.type in ("heading_open", "heading_close")]
    top = min((int(t.tag[1]) for t in headings), default=1)
    for heading in headings:
        heading.tag = f"h{min(6, int(heading.tag[1]) - top + state.env['level'])}"
    for token in state.tokens:
        if token.children:
            token.children = _without_images(token.children, state)


def _without_images(tokens: list[Token], state: StateCore) -> list[Token]:
    shown: list[Token] = []
    linked = False
    for token in tokens:
        if token.type == "link_open":
            linked = bool(token.attrs["href"])  # `[text]()` has none.
            if linked:
                shown.append(_link(str(token.attrs["href"]), token.attrs.get("title")))
        elif token.type == "link_close":
            if linked:
                shown.append(token)
            linked = False
        elif token.type == "image":
            address = str(token.attrs["src"])
            alt = state.md.renderer.renderInlineAsText(token.children, state.md.options, state.env)
            text = Token("text", "", 0, content=alt or address)
            # A link can't hold another one.
            alone = address and not linked
            shown += [_link(address), text, Token("link_close", "a", -1)] if alone else [text]
        else:
            shown.append(token)
    return shown


def _link(address: str, title: str | int | float | None = None) -> Token:
    # On the board, dragging a link drags its card, as with the card's own.
    attrs = {"href": address, "draggable": "false"} | ({"title": title} if title else {})
    return Token("link_open", "a", 1, attrs=attrs)


def _parser() -> MarkdownIt:
    # `breaks`: agents and t3rig's own messages put things on lines of their own.
    options = {"html": False, "linkify": True, "breaks": True}
    parser = _Markdown("commonmark", options).enable(["table", "strikethrough", "linkify"])
    # Only whole http(s) addresses: no guessing, which takes `page.py` for a website.
    parser.linkify = LinkifyIt(
        {"ftp:": None, "//": None, "mailto:": None},
        {"fuzzy_link": False, "fuzzy_email": False, "fuzzy_ip": False},
    )
    parser.core.ruler.push("fit_page", _fit_page)
    return parser


_PARSER = _parser()


@lru_cache(maxsize=1024)
def in_line(text: str) -> Markup:
    """The same for a text on one line, such as a question's title: only bold, code and links."""
    return Markup(_PARSER.renderInline(text, {"level": 6}))


@lru_cache(maxsize=256)  # The pages are made again at every change.
def markdown(text: str, level: int) -> Markup:
    """The text as HTML that's safe on a page. Its highest heading gets this level."""
    return Markup(_PARSER.render(text, {"level": level}))
