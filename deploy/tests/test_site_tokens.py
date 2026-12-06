"""The site wears the app's tokens, from one generated file (audit UI-03).

``deploy/site/assets/tokens.css`` is written by ``tools/build_site_tokens.py``
from the tracked ``config/theme.toml``. These tests fail when it is stale, when
a page stops reading it, or when the old violet palette creeps back.
"""
import importlib.util
import pathlib
import re
import shutil
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from shared import site_tokens  # noqa: E402

SITE = ROOT / "deploy" / "site"
TOKENS = SITE / "assets" / "tokens.css"
PAGES = ("index.html", "glossary.html", "report.html", "ideas.html",
         "blog.html", "live.html")
# The pre-UI-03 violet: the accent, its stand-in, and two steps of its ramp.
VIOLET = ("9184d9", "a7a1db", "968ae0", "796cbf")


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_site_tokens", ROOT / "tools" / "build_site_tokens.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_tokens_css_is_current():
    theme = tomllib.loads((ROOT / "config" / "theme.toml").read_text(encoding="utf-8"))
    assert TOKENS.read_text(encoding="utf-8") == site_tokens.render_tokens(theme), (
        "tokens.css is stale: run tools/build_site_tokens.py and commit it")


def test_the_builder_check_passes_on_the_committed_file():
    assert _builder().main(["--check"]) == 0


def test_an_override_never_reaches_the_site(tmp_path, monkeypatch):
    shutil.copy(ROOT / "config" / "theme.toml", tmp_path / "theme.toml")
    (tmp_path / "local").mkdir()
    (tmp_path / "local" / "theme.toml").write_text(
        '[menu]\naccent = "#ff0000"\n', encoding="utf-8")
    monkeypatch.setenv("TRADING_CONFIG_OVERRIDES_IN_TESTS", "1")  # overrides ON: still ignored
    builder = _builder()
    monkeypatch.setattr(builder, "THEME_TOML", tmp_path / "theme.toml")
    css = builder.render()
    assert "#ff0000" not in css
    assert "--color-accent: #6b86ff;" in css


def test_every_page_links_tokens_before_nocturne():
    for page in PAGES:
        html = (SITE / page).read_text(encoding="utf-8")
        t, n = html.find('href="assets/tokens.css"'), html.find('href="assets/nocturne.css"')
        assert t != -1 and n != -1 and t < n, page


def test_no_violet_left():
    for path in SITE.rglob("*"):
        if path.is_file() and path.suffix in {".css", ".html", ".js", ".svg"} \
                and path != TOKENS:
            text = path.read_text(encoding="utf-8").lower()
            for hexcode in VIOLET:
                assert hexcode not in text, f"{path.relative_to(ROOT)} holds #{hexcode}"


def test_stylesheets_declare_no_colour_or_font_tokens():
    for name in ("nocturne.css", "site.css"):
        css = (SITE / "assets" / name).read_text(encoding="utf-8")
        found = re.findall(r"(--(?:color|font)-[\w-]+)\s*:", css)
        assert not found, f"{name} declares {found}: they belong in tokens.css"
