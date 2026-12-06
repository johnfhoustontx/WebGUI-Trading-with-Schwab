"""The app and the live screens load their fonts from their own origin (audit UI-03).

``config/theme.toml``'s two ``font_url`` keys point at ``/static/fonts/fonts.css``;
the head builders add Google's preconnect only when an operator types a Google
URL into Settings -> Appearance.
"""
import pathlib

from pages.options import theme

ROOT = pathlib.Path(__file__).resolve().parents[2]
SHIPPED = theme.load_theme(ROOT / "config" / "theme.toml")


def test_the_shipped_font_links_are_local():
    for html in (theme.build_font_head_html(SHIPPED),
                 theme.build_brand_font_head_html(SHIPPED)):
        assert 'href="/static/fonts/fonts.css"' in html
        assert "googleapis" not in html and "gstatic" not in html
        assert "preconnect" not in html


def test_a_google_url_still_gets_its_preconnect():
    url = "https://fonts.googleapis.com/css2?family=Inter&display=swap"
    t = {"typography": {"font_url": url}, "brand": {"font_url": url}}
    for html in (theme.build_font_head_html(t), theme.build_brand_font_head_html(t)):
        assert '<link rel="preconnect" href="https://fonts.googleapis.com">' in html
        assert f'href="{url}"' in html


def test_the_stylesheet_the_app_links_is_served():
    assert (ROOT / "webgui" / "static" / "fonts" / "fonts.css").is_file()
