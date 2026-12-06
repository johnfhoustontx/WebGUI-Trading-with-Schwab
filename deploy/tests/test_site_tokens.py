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
# The pre-UI-03 palette: the violet accent, its stand-in, two steps of its
# ramp, the charcoal page and its text.
VIOLET = ("9184d9", "a7a1db", "968ae0", "796cbf", "161826", "e9e9ed")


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


# --- the wordmark and the marks (Task 5) ------------------------------------

def _rule(css, selector):
    m = re.search(rf"(?m)^{re.escape(selector)}\s*\{{([^}}]*)\}}", css)
    assert m, selector
    return {k.strip(): v.strip() for k, _, v in
            (d.partition(":") for d in m.group(1).split(";")) if v.strip()}


def test_the_lockup_wears_the_apps_wordmark():
    brand = _rule((SITE / "assets" / "site.css").read_text(encoding="utf-8"), ".ns-brand")
    assert brand["font-family"] == "var(--font-brand)"
    assert brand["font-weight"] == "var(--font-brand-weight)"
    assert brand["letter-spacing"] == "var(--brand-tracking)"


def test_the_site_mark_is_the_apps_mark():
    app = ROOT / "webgui" / "static" / "img" / "neuralstrike-mark.svg"
    assert (SITE / "assets" / "mark.svg").read_bytes() == app.read_bytes()


def test_the_favicon_wears_the_app_colours():
    svg = (SITE / "assets" / "favicon.svg").read_text(encoding="utf-8").lower()
    for colour in ("#0c1020", "#6b86ff", "#eef1f6"):
        assert colour in svg, colour
    for old in ("#161826", "#e9e9ed"):
        assert old not in svg, old


def _has_accent(path, size):
    from PIL import Image
    im = Image.open(path)
    assert im.size == size, (path.name, im.size)
    raw = im.convert("RGB").tobytes()
    px = zip(raw[0::3], raw[1::3], raw[2::3])
    return any(abs(r - 107) < 24 and abs(g - 134) < 24 and abs(b - 255) < 24 for r, g, b in px)


def test_the_raster_icons_carry_the_accent():
    assert _has_accent(SITE / "favicon.ico", (48, 48))
    assert _has_accent(SITE / "apple-touch-icon.png", (180, 180))
    assert _has_accent(SITE / "assets" / "social.png", (1200, 630))


def test_the_social_image_has_no_violet():
    from PIL import Image
    raw = Image.open(SITE / "assets" / "social.png").convert("RGB").tobytes()
    px = zip(raw[0::3], raw[1::3], raw[2::3])
    assert not any(abs(r - 145) < 12 and abs(g - 132) < 12 and abs(b - 217) < 12
                   for r, g, b in px), "the old violet #9184d9 is still drawn"


# --- pages written before UI-03 (generated, kept forever) -------------------

def test_a_page_that_links_only_nocturne_still_gets_the_tokens_and_fonts():
    """A trade idea's page (deploy/site/t/<id>/) is written ONCE and kept: those
    on prod link nocturne.css and site.css and nothing else. nocturne.css
    imports the tokens and the fonts itself, so they keep their colours."""
    css = (SITE / "assets" / "nocturne.css").read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S).lstrip()
    imports = re.findall(r'@import url\("([^"]+)"\);', body)
    assert imports[:2] == ["fonts/fonts.css", "tokens.css"], imports
    assert body.startswith("@import"), "an @import must come first or it is ignored"


def test_page_writers_carry_the_new_page_colour():
    for rel in ("services/blog_svc/sitewriter.py", "services/options_svc/trade_pages.py"):
        text = (ROOT / rel).read_text(encoding="utf-8").lower()
        assert "161826" not in text, rel
        assert '<meta name="theme-color" content="#0c1020">' in text, rel
