"""One word per idea in a header or label (audit UI-14/15).

The owner's words (2026-12-06) are ``copy.PNL``, ``copy.EXPIRY`` and
``copy.CONTRACTS``. A page that writes "P&L", "Profit / loss", or a bare
"Expiration" / "Exp" / "Qty" / "Quantity" label has a second word for one of
them. Spelled-out shortenings ride along: "Accel", "Partic.", "Pctl", "BE".
"""
import pathlib
import re

from pages import copy

WEBGUI = pathlib.Path(__file__).resolve().parents[1]

_BANNED = re.compile(
    r"""P&L|P&amp;L|Profit / loss"""
    r"""|["'](Expiration|Exp|Qty|QTY|Quantity|Accel|Partic\.|Pctl|BE|Net Prem)["']\s*[,)\]}]""")

# A stock leg's quantity is 100-share lots, not contracts: the leg editor keeps
# a word that fits both. "Net Prem" survives only as an internal view key, the
# ``?tab=`` slug and the label map's own entry.
_ALLOWED = {
    ("pages/options/leg_editor.py", "Qty"), ("pages/options/leg_editor.py", "QTY"),
    ("pages/options/gamma.py", "Net Prem"),
}


def test_the_three_words():
    assert (copy.PNL, copy.EXPIRY, copy.CONTRACTS) == ("P/L", "Expiry", "Contracts")


def test_no_page_has_a_second_word_for_one_idea():
    found = []
    for path in WEBGUI.rglob("*.py"):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(WEBGUI).as_posix()
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            m = _BANNED.search(line)
            if m and line.lstrip()[:1] != "#" and (rel, m.group(1)) not in _ALLOWED:
                found.append(f"{rel}:{n}: {line.strip()}")
    assert found == []
