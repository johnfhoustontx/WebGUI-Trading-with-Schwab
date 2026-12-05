"""The active tab glows (2026-12-05, the owner's ask): on every screen with two
or more tabs, the selected one carries a glow in the menu accent, so it can be
found at a glance.

Both tab families get it: the group strip under the header (``.compact-tabs``,
built by ``frame``) and a page's own view tabs (``.compact-subtabs``, from
``shell.SUBTAB_CSS``). A strip of ONE tab gets none (``:not(:only-child)``):
there is nothing to pick it out from. ``[menu] accent`` colours it and
``[menu] tab_glow`` sizes it, 0 turning it off.
"""
import ast
import pathlib
import re

import frame
import shell
from pages import appearance
from pages.options import theme

WEBGUI = pathlib.Path(__file__).resolve().parents[1]
STRIPS = (".compact-tabs", ".compact-subtabs")


def _rule(css, selector):
    """The declarations of the rule whose selector list includes ``selector``."""
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        if selector in [s.strip() for s in m.group(1).split(",")]:
            return m.group(2)
    return None


def _active(strip):
    return f"{strip} .q-tab--active:not(:only-child)"


def _menu(**over):
    m = {k: "" for k in theme._DEFAULTS["menu"]}
    m.update(over)
    return {"menu": m}


def test_the_stock_css_glows_the_active_tab_of_both_strips():
    for css, strip in ((frame._NAV_CSS, ".compact-tabs"),
                       (shell.SUBTAB_CSS, ".compact-subtabs")):
        body = _rule(css, _active(strip))
        assert body and "box-shadow" in body, strip
        assert "#6b86ff" in body, f"{strip} glows in the stock accent"


def test_a_lone_tab_does_not_glow():
    """The rule is keyed on ``:not(:only-child)``, never on the bare active tab."""
    for css, strip in ((frame._NAV_CSS, ".compact-tabs"),
                       (shell.SUBTAB_CSS, ".compact-subtabs")):
        bare = _rule(css, f"{strip} .q-tab--active")
        assert not bare or "box-shadow" not in bare, strip


def test_the_glow_follows_the_menu_accent():
    css = theme.build_nav_css(_menu(accent="#ff8800"))
    for strip in STRIPS:
        body = _rule(css, _active(strip))
        assert body and "#ff8800" in body and "box-shadow" in body, strip


def test_the_glow_size_is_the_operators():
    css = theme.build_nav_css(_menu(tab_glow="20"))
    for strip in STRIPS:
        assert "20px" in _rule(css, _active(strip)), strip


def test_a_glow_of_zero_turns_it_off():
    css = theme.build_nav_css(_menu(tab_glow="0"))
    for strip in STRIPS:
        assert "box-shadow:none" in _rule(css, _active(strip)).replace(" ", ""), strip


def test_the_stock_menu_emits_no_glow_override():
    """All-default config keeps build_nav_css empty: the stock rule stands."""
    assert theme.build_nav_css(_menu()) == ""


def test_the_shipped_theme_sets_the_glow():
    assert theme.load_theme()["menu"]["tab_glow"] == "12"


def test_the_glow_size_is_on_the_appearance_page_and_checked():
    keys = [k for _l, _kind, ks in appearance.GROUPS for _s, k in ks]
    assert "tab_glow" in keys
    for ok in ("", "0", "12", "12px", "32"):
        assert appearance.field_error("menu", "tab_glow", ok) is None, ok
    for bad in ("big", "-4", "40", "12;}"):
        assert appearance.field_error("menu", "tab_glow", bad), bad


def test_every_tab_strip_in_the_app_wears_one_of_the_two_classes():
    """The glow reaches a strip through its class. A page that built a bare
    ``ui.tabs()`` would draw its active tab with no glow."""
    bare = []
    for path in WEBGUI.rglob("*.py"):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        src = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(src)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "tabs"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "ui"):
                # The class is chained on the same line as the call.
                line = src.splitlines()[node.lineno - 1]
                if not any(s.lstrip(".") in line for s in STRIPS):
                    bare.append(f"{path.relative_to(WEBGUI)}:{node.lineno}")
    assert not bare, f"tab strips without a glow class: {bare}"
