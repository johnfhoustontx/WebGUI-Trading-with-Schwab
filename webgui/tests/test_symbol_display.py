"""Index symbols on screen without Schwab's dollar sign (webgui/symbol_display.py).

The browser rule is one regular expression in the syntax Python and JavaScript
share, so the cases a reader sees are checked here with ``re``; the wiring
tests prove both origins load it and Settings -> Configuration opts out.
"""
import pathlib
import re
from types import SimpleNamespace

import pytest

import symbol_display
from pages import ui_kit as kit

WEBGUI = pathlib.Path(__file__).resolve().parents[1]
_RE = re.compile(symbol_display.PATTERN)


def _shown(text):
    return _RE.sub(r"\1\2", text)


@pytest.mark.parametrize("raw, shown", [
    ("$SPX", "SPX"),
    ("$SPX net GEX", "SPX net GEX"),
    ("VIX at 14 ($VIX1D 11)", "VIX at 14 (VIX1D 11)"),
    ("$ADVN-$DECN", "ADVN-DECN"),
    ("$SPX / $NDX", "SPX / NDX"),
    ("$NYHGH.X", "NYHGH.X"),
    ("/ES and /NQ", "/ES and /NQ"),               # futures keep the slash
    ("SPY 450.00", "SPY 450.00"),
])
def test_an_index_loses_its_dollar(raw, shown):
    assert _shown(raw) == shown


@pytest.mark.parametrize("money", [
    "$136.4M", "$1,250.00", "-$45.10", "$0.85 credit", "US$5", "a$SPX", "$$SPX",
    "$spx",
])
def test_money_and_non_symbols_are_untouched(money):
    assert _shown(money) == money


def test_the_script_carries_the_same_pattern_and_the_opt_out():
    js = symbol_display.SYMBOL_DISPLAY_JS
    assert repr(symbol_display.PATTERN) in js
    assert repr(symbol_display.RAW_CLASS) in js
    assert "MutationObserver" in js
    assert symbol_display.HEAD_HTML.startswith("<script>")


@pytest.mark.parametrize("entry", ["main.py", "live_main.py"])
def test_both_origins_load_the_rule(entry):
    src = (WEBGUI / entry).read_text(encoding="utf-8")
    assert "ui.add_head_html(symbol_display.HEAD_HTML)" in src


def test_the_config_editor_keeps_the_raw_names():
    src = (WEBGUI / "pages" / "config_editor.py").read_text(encoding="utf-8")
    assert "page_col.classes(symbol_display.RAW_CLASS)" in src


def test_the_x_feed_keeps_its_cashtags():
    src = (WEBGUI / "pages" / "xfeed.py").read_text(encoding="utf-8")
    assert "kit.page().classes(symbol_display.RAW_CLASS)" in src


# --- the Symbol box: the page holds $SPX, the box shows SPX ------------------

def test_the_symbol_box_shows_the_plain_name():
    model = kit.SymbolInput._value_to_model_value
    assert model(None, "$SPX") == "SPX"
    assert model(None, "/ES") == "/ES"
    assert model(None, "SPY") == "SPY"


def test_a_plain_index_typed_in_the_box_reaches_the_page_as_the_index():
    box = object.__new__(kit.SymbolInput)
    for typed, held in (("SPX", "$SPX"), ("spx", "$SPX"), ("SPY", "SPY"),
                        ("/ES", "/ES"), ("", "")):
        assert box._event_args_to_value(SimpleNamespace(args=typed)) == held
    assert kit.SymbolInput._value_to_event_value(None, "NDX") == "$NDX"


def test_symbol_choices_label_each_value_plainly():
    assert kit.symbol_choices(["$SPX", "SPY", "/ES"]) == {
        "$SPX": "SPX", "SPY": "SPY", "/ES": "/ES"}
