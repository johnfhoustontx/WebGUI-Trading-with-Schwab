"""One profit-and-loss green and red (audit UI-02, 2026-12-06).

The audit counted at least nine greens and ten reds for profit and loss: the
paper books at Material's ``#66bb6a`` / ``#ef5350`` (the theme's OLD built-in
default, copied out before Settings → Appearance could move it), the Strategy
Finder and the Signal Desk at Tailwind's ``#34d399`` / ``#f87171``, the board
at ``emerald`` / ``rose``. Every page now takes the pair from
``pages/options/theme.py``: ``POS_HEX`` / ``NEG_HEX`` (and ``POS_RGB`` /
``NEG_RGB``) for a chart or an SVG, ``TXT_POS`` / ``TXT_NEG``, ``FILL_POS`` /
``FILL_NEG`` and the badge tokens for a class.

This test reads the STRING LITERALS of every page module (comments and
docstrings are not drawn, so they do not count) and fails on a green or red
written in place. The files listed in ``CEILING`` hold greens and reds that
mean something else - the Dealer Positioning palette, a gauge's gradient, a
news category - and may only shrink.
"""
import ast
import colorsys
import pathlib
import re

WEBGUI = pathlib.Path(__file__).resolve().parents[1]
PAGES = WEBGUI / "pages"

HEX = re.compile(r"#([0-9a-fA-F]{6})\b")
NAMED = re.compile(r"\b(?:text|bg|border(?:-[lrtb])?|fill|stroke|ring|outline)-"
                   r"(?:green|red|emerald|rose|lime)-\d{3}\b")

# What each listed file may still hold, and why. Lower a number when you
# remove one; never raise it.
CEILING = {
    # The Dealer Positioning page draws from its own palette (gamma.palette)
    # plus a per-symbol colour key; neither is a profit or a loss.
    "pages/options/gamma.py": 11,
    # The 3D gauges' and the regime strip's lit-segment gradients.
    "pages/gauge3d.py": 5,
    "pages/regime_strip.py": 3,
    # The Calculator family's call / put teal and pink (its CALC tokens' twin),
    # and the Calculator matrix's light profit text.
    "pages/structure.py": 2,
    "pages/options/calculator.py": 1,
    # UI-04: the entry panel and the leg editor still carry the old navy kit.
    "pages/options/entry_panel.py": 2,
    "pages/options/leg_editor.py": 2,
    # Rescue's heat scale runs green, amber, ORANGE, red: the orange step sits
    # between the theme's warning and negative and has no token of its own.
    "pages/options/rescue.py": 1,
    # The Macro Board's per-group category colour.
    "pages/market.py": 1,
    # News, X Feed and the cards page: category badges and error dots (UI-07).
    "pages/news.py": 12,
    "pages/news_view.py": 2,
    "pages/xfeed_parts.py": 6,
    "pages/xfeed.py": 1,
    "pages/x_post.py": 1,
    "pages/social_cards.py": 2,
}


def _docstrings(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                out.add(id(first.value))
    return out


def _is_green_or_red(h):
    r, g, b = (int(h[k:k + 2], 16) / 255 for k in (0, 2, 4))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    if sat < 0.35 or light < 0.3 or light > 0.85:
        return False
    deg = hue * 360
    return 90 <= deg <= 170 or deg >= 340 or deg <= 15


def _hits(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = _docstrings(tree)
    found = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in skip):
            found += [m.group(0) for m in HEX.finditer(node.value)
                      if _is_green_or_red(m.group(1))]
            found += NAMED.findall(node.value)
    return found


def _counts():
    out = {}
    for path in sorted(PAGES.rglob("*.py")):
        if "tests" in path.parts or path.name == "theme.py":
            continue
        hits = _hits(path)
        if hits:
            out[path.relative_to(WEBGUI).as_posix()] = hits
    return out


def test_no_page_writes_its_own_green_or_red():
    bad = {f: h for f, h in _counts().items() if f not in CEILING}
    assert not bad, ("take the pair from theme (POS_HEX / NEG_HEX, TXT_POS / "
                     f"TXT_NEG, FILL_POS / FILL_NEG): {bad}")


def test_the_ceilings_only_shrink():
    counts = {f: len(h) for f, h in _counts().items()}
    for f, ceiling in CEILING.items():
        got = counts.get(f, 0)
        assert got <= ceiling, f"{f}: {got} greens / reds, ceiling {ceiling}"
        assert got == ceiling, f"{f} dropped to {got}: lower its ceiling"


def test_the_theme_exposes_the_pair_for_charts_and_classes():
    from pages.options import theme
    s = theme.THEME["semantic"]
    assert theme.POS_HEX == s["positive"] and theme.NEG_HEX == s["negative"]
    assert theme.WARN_HEX == s["warning"] and theme.NEUTRAL_HEX == s["neutral"]
    assert theme.POS_RGB == theme.hex_rgb(s["positive"])
    assert theme.NEG_RGB == theme.hex_rgb(s["negative"])
    assert f"bg-[{s['positive']}]" in theme.FILL_POS
    assert f"bg-[{s['negative']}]" in theme.FILL_NEG


def test_the_classifier_sees_the_pairs_the_audit_found():
    for h in ("66bb6a", "ef5350", "34d399", "f87171", "4caf50", "00E5A0"):
        assert _is_green_or_red(h), h
    for h in ("ffa726", "42a5f5", "8891ab", "6b86ff"):
        assert not _is_green_or_red(h), h
