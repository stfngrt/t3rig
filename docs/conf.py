"""Sphinx configuration for the t3rig docs."""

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
    "source_repository": "https://gitlab.com/stfngrt/t3rig/",
    "source_branch": "main",
    "source_directory": "docs/",
}

ogp_site_url = "https://stfngrt.github.io/t3rig/"
ogp_site_name = "t3rig"
ogp_image = "https://stfngrt.github.io/t3rig/_static/icon.svg"
ogp_description_length = 200
