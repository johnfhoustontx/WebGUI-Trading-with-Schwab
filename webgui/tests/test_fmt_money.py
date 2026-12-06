"""One money formatter (audit UI-08).

Twelve pages wrote their own dollar helper: ``$45.00k`` beside ``$45.00K``,
``$0.00`` for a figure that was never read, ``-$0.00`` for a loss that rounds
to nothing. Every dollar figure now comes from ``fmt.money`` /
``fmt.money_short``, and a page's own helper may only wrap them.
"""
import ast
import pathlib

import pytest

from pages import fmt

WEBGUI = pathlib.Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("v, signed, want", [
    (-0.001, False, "$0.00"), (-0.004, True, "$0.00"), (0.004, True, "$0.00"),
    (-0.005, False, "-$0.01"), (1250, False, "$1,250.00"), (-40, False, "-$40.00"),
    (61.5, True, "+$61.50"), (None, False, fmt.NO_READING), (True, False, fmt.NO_READING),
])
def test_money_decides_the_sign_after_rounding(v, signed, want):
    assert fmt.money(v, signed=signed) == want


@pytest.mark.parametrize("v, want", [(45_000, "$45.00K"), (-0.001, "$0.00"),
                                     (-2_130_000, "-$2.13M"), (None, fmt.NO_READING)])
def test_money_short_is_capital_and_never_minus_zero(v, want):
    assert fmt.money_short(v) == want


_HELPER_NAMES = {"_money", "money", "_dollars", "_usd", "_cash", "_fmt_money"}
_FMT_CALLS = {"money", "money_short", "price", "NO_READING"}


def test_no_page_formats_dollars_itself():
    """A page's money helper must reach ``fmt``; a body of its own is a 13th copy."""
    found = []
    for path in WEBGUI.rglob("*.py"):
        if "tests" in path.parts or path.name == "fmt.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in _HELPER_NAMES:
                names = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
                names |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
                if not names & _FMT_CALLS:
                    found.append(f"{path.relative_to(WEBGUI)}:{node.lineno} {node.name}")
    assert found == []


def test_no_page_spells_a_missing_value_its_own_way():
    """The en dash stood in for "nothing measured" on the Macro Board; the mark
    is ``fmt.NO_READING``, the em dash."""
    src = (WEBGUI / "pages" / "market.py").read_text(encoding="utf-8")
    assert '_DASH = "–"' not in src
