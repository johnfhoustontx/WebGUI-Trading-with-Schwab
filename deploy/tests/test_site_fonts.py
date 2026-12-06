"""The fonts every surface loads are on its own origin (audit UI-03).

IBM Plex Sans, IBM Plex Mono and Montserrat ship twice: once under
``webgui/static/fonts/`` (served at ``/static/fonts/`` by the app and the live
screens) and once under ``deploy/site/assets/fonts/`` (served by Caddy for the
site, whose Blog entries may load fonts from the site's origin only). The two
copies must be the same files, or the site and the app drift apart again.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
APP_FONTS = ROOT / "webgui" / "static" / "fonts"
SITE_FONTS = ROOT / "deploy" / "site" / "assets" / "fonts"
SITE = ROOT / "deploy" / "site"
PAGES = ("index.html", "glossary.html", "report.html", "ideas.html",
         "blog.html", "live.html")


def _files(folder):
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def test_the_two_copies_are_the_same_files():
    app, site = _files(APP_FONTS), _files(SITE_FONTS)
    assert app, "no fonts shipped"
    assert app.keys() == site.keys()
    for name in app:
        assert app[name] == site[name], name


def test_fonts_css_names_only_files_that_ship_and_are_woff2():
    css = (SITE_FONTS / "fonts.css").read_text(encoding="utf-8")
    urls = re.findall(r'url\("([^"]+)"\)', css)
    assert urls
    for url in urls:
        assert "/" not in url, f"{url}: fonts.css must use relative names, for both origins"
        assert (SITE_FONTS / url).read_bytes()[:4] == b"wOF2", url


def test_fonts_css_declares_the_three_families():
    css = (SITE_FONTS / "fonts.css").read_text(encoding="utf-8")
    families = set(re.findall(r"font-family:\s*'([^']+)'", css))
    assert families == {"IBM Plex Sans", "IBM Plex Mono", "Montserrat"}


def test_each_family_ships_its_licence():
    for name in ("OFL-ibmplexsans.txt", "OFL-ibmplexmono.txt", "OFL-montserrat.txt"):
        assert "SIL Open Font License" in (SITE_FONTS / name).read_text(encoding="utf-8")


def test_every_page_loads_the_fonts_first():
    for page in PAGES:
        html = (SITE / page).read_text(encoding="utf-8")
        f, t = html.find('href="assets/fonts/fonts.css"'), html.find('href="assets/tokens.css"')
        assert f != -1 and f < t, page


def test_no_page_or_stylesheet_uses_inter():
    """Inter left the site's pages in UI-03. Its two files STAY in assets/:
    shared/card_draw.py draws every social card with it, and the market-report
    documents already published under r/ name them in their own @font-face."""
    assert (SITE / "assets" / "inter-latin.woff2").is_file()
    assert (SITE / "assets" / "inter-latin-ext.woff2").is_file()
    for path in SITE.rglob("*"):
        if path.is_file() and path.suffix in {".css", ".html", ".js"}:
            text = path.read_text(encoding="utf-8")
            assert "inter-latin" not in text, path
            assert '"Inter"' not in text, path
