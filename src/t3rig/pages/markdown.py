"""Agents' texts as formatted Markdown, for the pages.

The pages can move and approve cards, so nothing in a text may act on them: HTML is shown as text,
and only web and mail addresses become links. Opening a page may load pictures only from where the
project's own tracker and code host keep uploads, and from the hosts that `uploads` in `tasks.yaml`
names: any other address could tell its owner who reads the page, or carry something out. So all
other images are links."""

import re
from collections.abc import Callable
from functools import lru_cache
from urllib.parse import urlsplit

from linkify_it import LinkifyIt
from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token
from markupsafe import Markup

LINKS = re.compile(r"https?://|mailto:", re.IGNORECASE)
type Uploads = tuple[tuple[str, Callable[[str], bool]], ...]  # See `services.uploads`.


class _Markdown(MarkdownIt):
    def validateLink(self, url: str) -> bool:
        return LINKS.match(url) is not None


def _fit_page(state: StateCore) -> None:
    """Put the headings below the page's own, and links in place of other images."""
    headings = [t for t in state.tokens if t.type in ("heading_open", "heading_close")]
    top = min((int(t.tag[1]) for t in headings), default=1)
    for heading in headings:
        heading.tag = f"h{min(6, int(heading.tag[1]) - top + state.env['level'])}"
    for token in state.tokens:
        if token.children:
            token.children = _with_links(token.children, state)


def _with_links(tokens: list[Token], state: StateCore) -> list[Token]:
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
            inside = Token("text", "", 0, content=alt or address)
            picture = _is_upload(address, state.env.get("uploads", ()))
            if picture:
                inside = _picture(address, inside)
            # A link can't hold another one.
            alone = address and not linked
            link = _link(address, new_tab=picture)
            shown += [link, inside, Token("link_close", "a", -1)] if alone else [inside]
        else:
            shown.append(token)
    return shown


def _is_upload(address: str, uploads: Uploads) -> bool:
    try:
        parts = urlsplit(address)
    except ValueError:
        return False
    # The whole `netloc`, so that a user name or a port makes it another place.
    return (parts.scheme, parts.query, parts.fragment) == ("https", "", "") and any(
        parts.netloc.lower() == host.lower() and is_upload(parts.path)
        for host, is_upload in uploads
    )


def _picture(address: str, text: Token) -> Token:
    """The browser shows the text, inside the link, if it can't load the picture."""
    # `src` comes last: some browsers start loading before they read what follows it.
    attrs = {"alt": "", "loading": "lazy", "referrerpolicy": "no-referrer", "draggable": "false"}
    return Token("image", "img", 0, attrs=attrs | {"src": address}, children=[text])


def _link(address: str, title: str | int | float | None = None, new_tab: bool = False) -> Token:
    # On the board, dragging a link drags its card, as with the card's own.
    attrs = {"href": address, "draggable": "false"} | ({"title": title} if title else {})
    if new_tab:  # A picture is looked at while answering, and what's written is only in the page.
        attrs |= {"target": "_blank", "rel": "noreferrer"}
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
    """The same for a text on one line, such as a question's title: only bold, code and links,
    also in place of every image."""
    return Markup(_PARSER.renderInline(text, {"level": 6}))


@lru_cache(maxsize=256)  # The pages are made again at every change.
def markdown(text: str, level: int, uploads: Uploads = ()) -> Markup:
    """The text as HTML that's safe on a page. Its highest heading gets this level, and it shows
    the pictures from these places."""
    return Markup(_PARSER.render(text, {"level": level, "uploads": uploads}))
