"""Write the public site's colour and font tokens from the app's theme (audit UI-03).

    python tools/build_site_tokens.py          # write deploy/site/assets/tokens.css
    python tools/build_site_tokens.py --check  # exit 1 if the file is stale

Reads the TRACKED ``config/theme.toml`` itself, never the operator's
``config/local/theme.toml``: a personal Settings -> Appearance edit must not
reach the public site. Run it after changing ``theme.toml`` and commit both;
``deploy/tests/test_site_tokens.py`` fails until you do.
"""
import pathlib
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import repo_paths  # noqa: E402
from shared import site_tokens  # noqa: E402

THEME_TOML = pathlib.Path(repo_paths.THEME_TOML)
TOKENS_CSS = pathlib.Path(repo_paths.SITE_ROOT) / "assets" / "tokens.css"


def render():
    """The tokens for the tracked theme file (no override layer)."""
    with open(THEME_TOML, "rb") as fh:
        return site_tokens.render_tokens(tomllib.load(fh))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    css = render()
    if "--check" in argv:
        try:
            current = TOKENS_CSS.read_text(encoding="utf-8")
        except OSError:
            current = None
        if current != css:
            print(f"{TOKENS_CSS} is stale: run tools/build_site_tokens.py", file=sys.stderr)
            return 1
        return 0
    TOKENS_CSS.write_text(css, encoding="utf-8", newline="\n")
    print(f"wrote {TOKENS_CSS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
