"""The entry panel and the leg editor follow the theme (audit UI-04).

They hard-coded the pre-Deep-Slate navy (``#101a30``, ``#213152``, ``#3b82f6``,
2-3 px radii, 8-9 px caps) on three PUBLIC tools - the Calculator, the
Simulator and Expected Move - and ignored Settings -> Appearance.
"""
import copy
import inspect
import re

from pages.options import entry_panel as EP
from pages.options import leg_editor as LE
from pages.options import simulator as SIM
from pages.options import theme as T

HEX = re.compile(r"#[0-9a-fA-F]{6}\b")


def _code(obj):
    """The builder's source without its comment lines."""
    return "\n".join(line for line in inspect.getsource(obj).splitlines()
                     if not line.strip().startswith("#"))


def test_neither_builder_writes_a_colour():
    for fn in (EP._panel_tokens, LE._leg_tokens):
        assert not HEX.findall(_code(fn)), fn.__name__


def test_the_defaults_are_the_live_theme():
    assert EP.DEFAULT_PANEL_TOKENS == EP._panel_tokens(T.THEME)
    assert LE.DEFAULT_LEG_TOKENS == LE._leg_tokens(T.THEME)


def test_a_changed_theme_reaches_both():
    th = copy.deepcopy(T.THEME)
    th["palette"]["card_border"] = "#123456"
    th["semantic"]["positive"] = "#00ff00"
    th["calc"]["accent"] = "#abcdef"
    assert "#123456" in EP._panel_tokens(th)["frame"]
    assert EP._panel_tokens(th)["bid"] == "text-[#00ff00]"
    assert "#123456" in LE._leg_tokens(th)["frame"]
    assert "#abcdef" in LE._leg_tokens(th)["side_long"]


def test_no_two_pixel_radius_or_eight_pixel_caps_left():
    for tokens in (EP.DEFAULT_PANEL_TOKENS, LE.DEFAULT_LEG_TOKENS):
        joined = " ".join(tokens.values())
        assert "rounded-[2px]" not in joined and "rounded-[3px]" not in joined
        assert "text-[8px]" not in joined and "text-[10px]" not in joined


def test_the_simulator_tile_follows_the_theme():
    p = T.THEME["palette"]
    assert f"border-[{p['card_border']}]" in SIM._TILE
    assert f"bg-[{p['input_bg']}]" in SIM._TILE
