"""No page names one of Quasar's stock colours (audit UI-16).

``color="red"`` on a badge is Quasar's own #f44336, not the theme's. A state
colour is ``positive`` / ``negative`` / ``warning`` / ``info``, which
``theme.build_quasar_colors`` maps to ``[semantic]``.
"""
import pathlib
import re

WEBGUI = pathlib.Path(__file__).resolve().parents[1]
_STOCK = ("red", "pink", "purple", "deep-purple", "indigo", "blue", "light-blue",
          "cyan", "teal", "green", "light-green", "lime", "yellow", "amber",
          "orange", "deep-orange", "brown", "grey", "blue-grey")
_NAMED = re.compile(r"""color\s*=\s*["']?(%s)(?:-\d+)?\b""" % "|".join(
    re.escape(c) for c in sorted(_STOCK, key=len, reverse=True)))


def test_no_page_names_a_stock_quasar_colour():
    found = []
    for path in WEBGUI.rglob("*.py"):
        if "tests" in path.parts:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _NAMED.search(line) and "text-" not in line.split("color")[0][-6:]:
                found.append(f"{path.relative_to(WEBGUI)}:{n}: {line.strip()}")
    assert found == []
