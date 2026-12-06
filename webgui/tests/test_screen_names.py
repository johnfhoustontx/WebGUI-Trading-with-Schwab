"""One name per screen (audit UI-01): the rail, the browser title, the page
header and the public screen's title all read ``screen_names.NAMES``."""
import ast
import pathlib

import screen_names
from screen_names import NAMES

WEBGUI = pathlib.Path(__file__).resolve().parents[1]
PAGES = WEBGUI / "pages"

# Headers that are NOT a rail screen's name: a Settings tab, a sub-page reached
# from a screen, a dialog-sized page. Shrink-only: a rail screen never goes here.
NOT_A_SCREEN = {
    "Appearance",               # a Settings tab
    "Configuration",            # a Settings tab
    "General",                  # a Settings tab
    "EOD Report — Detail",      # a page under EOD Report
    "Weekly idea review",       # a page under EOD Report
    "Today's Live Orders",      # a page under Paper Ledger
    "Send Live Order",          # a page under Paper Ledger
}

# The public screens whose title is deliberately not the app's name.
PUBLIC_ONLY_TITLES = {
    "/options/rescue": "Rescue my Sh*tty trade",   # the site's brand for the form
}


def test_the_rail_reads_the_names():
    import frame
    assert frame._NAV_LABEL == NAMES


def test_every_public_screen_takes_its_apps_name():
    import live_screens
    for s in live_screens.SCREENS:
        want = PUBLIC_ONLY_TITLES.get(s.private_route, NAMES[s.private_route])
        assert s.title == want, (s.slug, s.title, want)


def test_the_four_names_the_owner_chose():
    assert NAMES["/market"] == "Macro Board"
    assert NAMES["/options/scanner"] == "Option Signals"
    assert NAMES["/options/gamma"] == "Dealer Positioning"
    assert NAMES["/options/income"] == "Income Window"


def test_a_misspelt_route_raises():
    import pytest
    with pytest.raises(KeyError):
        screen_names.name("/options/scaner")


def _header_literals():
    """(file, literal) for every ``kit.header("…")`` / ``header("…")`` whose
    first argument is a string written in place."""
    for path in PAGES.rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            f = node.func
            called = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if called != "header":
                continue
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                yield path.relative_to(WEBGUI).as_posix(), arg.value


def test_no_page_header_spells_a_screens_name():
    bad = [(p, s) for p, s in _header_literals() if s not in NOT_A_SCREEN]
    assert not bad, f"read the name from screen_names.name(route): {bad}"


def test_the_exceptions_are_not_screen_names():
    assert not NOT_A_SCREEN & set(NAMES.values())


def test_no_public_title_constant_spells_a_screens_name():
    """The ``*_live`` pages' ``TITLE`` constants named their screens again."""
    found = []
    for path in PAGES.rglob("*_live.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if (isinstance(node, ast.Assign) and any(
                    getattr(t, "id", "") == "TITLE" for t in node.targets)
                    and isinstance(node.value, ast.Constant)):
                found.append((path.name, node.value.value))
    allowed = set(PUBLIC_ONLY_TITLES.values())
    assert [f for f in found if f[1] not in allowed] == []
