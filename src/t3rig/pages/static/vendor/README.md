# Vendored scripts

Served by `t3rig serve`, so the page needs no CDN. Only the diagram has a build, whose result is here.

| File | Package | Source | License |
|---|---|---|---|
| `htmx.min.js` | htmx.org 2.0.4 | https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js | 0BSD, `LICENSE-htmx` |
| `sse.js` | htmx-ext-sse 2.2.2 | https://unpkg.com/htmx-ext-sse@2.2.2/sse.js | 0BSD, `LICENSE-htmx-ext-sse` |
| `diagram.js`, `diagram.css` | @xyflow/react 13.1.0, react and react-dom 19.3.1, and what they need | Built from `diagram/`: see `docs/development.md` | MIT and others, `LICENSE-diagram` |

The first two are unchanged. `page.css` is t3rig's own stylesheet for the page.
