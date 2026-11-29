"""pages.fmt.breakevens: the one reader of a breakeven field (2026-11-28).

The detail panel, the pre-trade checklist and the scanner's credit rows each
parsed the ``"put/call"`` string. Measured that day: the panel printed ``$nan``
and ``$inf`` for a non-finite breakeven, and the other two showed a dash for a
paper-ledger debit row's ``"a, b"`` that the panel read. Everything else agreed.
"""
import math
import pathlib

import pytest

from pages import fmt
from pages.options import checks, detail, scanner_structures

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("raw, want", [
    (None, []), (True, []), (99.4, [99.4]), (0, [0.0]), ("99.40", [99.4]),
    ("98.9/121.1", [98.9, 121.1]), ("98.90 / 121.10", [98.9, 121.1]),
    ("98.9, 121.1", [98.9, 121.1]),          # the ledger's pre-2026-09-13 debit join
    ("1,234.5", []),                         # a bare comma is not a separator
    ("nan", []), ("inf", []), ("98.9/nan", []), (math.nan, []), (math.inf, []),
    ("98.9/junk", []), ("", []), ("98.9/", []), ("-5/5", [-5.0, 5.0]),
])
def test_breakevens(raw, want):
    assert fmt.breakevens(raw) == want


def test_the_three_readers_agree():
    assert detail.breakevens is fmt.breakevens
    assert detail.breakeven_text("nan") == "—"
    assert checks._breakevens({"breakeven": "98.9, 121.1"}) == (98.9, 121.1)
    assert checks._breakevens({"breakevens": [121.1, 98.9]}) == (98.9, 121.1)
    assert scanner_structures._credit_breakevens("98.9, 121.1") == "98.90 / 121.10"
    assert scanner_structures._credit_breakevens("junk") == "—"
    for rel in ("webgui/pages/options/checks.py", "webgui/pages/options/scanner_structures.py"):
        assert '.split("/")' not in (ROOT / rel).read_text(encoding="utf-8"), rel
