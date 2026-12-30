"""Sphinx configuration for the t3rig docs."""

from docutils import nodes
from docutils.parsers.rst import Directive

from t3rig import __version__

project = "t3rig"
author = "Stefan Engert"
release = __version__

extensions = [
    "myst_parser",
    "sphinx_design",
    "sphinx_copybutton",
    "sphinxarg.ext",
    "sphinxext.opengraph",
]
myst_enable_extensions = ["colon_fence", "deflist"]
myst_heading_anchors = 3
exclude_patterns = ["_build", "agents"]  # agents/ is for agents' skills, not the site

html_theme = "furo"
html_title = "t3rig"
html_logo = "_static/icon.svg"
html_favicon = "_static/icon.svg"
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_theme_options = {
    "light_css_variables": {
        "color-brand-primary": "#2563eb",
        "color-brand-content": "#2563eb",
    },
    "dark_css_variables": {
        "color-brand-primary": "#7aa2f7",
        "color-brand-content": "#7aa2f7",
    },
    "source_repository": "https://github.com/stfngrt/t3rig/",
    "source_branch": "main",
    "source_directory": "docs/",
}

ogp_site_url = "https://stfngrt.github.io/t3rig/"
ogp_site_name = "t3rig"
ogp_image = "https://stfngrt.github.io/t3rig/_static/icon.svg"
ogp_description_length = 200


class Picture(Directive):
    """A picture of t3rig's pages from tests/helpers/pictures.py, light or dark as the site is. It
    leads to itself in full size. The text below its name is for those who can't see it."""

    required_arguments = 1
    has_content = True

    def run(self) -> list[nodes.Node]:
        depth = self.state.document.settings.env.docname.count("/")
        found = []
        for theme in ("light", "dark"):
            path = f"_static/pictures/{self.arguments[0]}-{theme}.png"
            image = nodes.image(uri=f"/{path}", alt=" ".join(self.content))
            link = nodes.reference("", "", image, refuri="../" * depth + path)
            link["classes"] += ["picture", f"only-{theme}"]
            found.append(link)
        return [nodes.paragraph("", "", *found)]


def setup(app) -> None:
    app.add_directive("picture", Picture)
