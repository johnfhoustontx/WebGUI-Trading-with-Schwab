"""No new literal hex colour classes (audit UI-07, 2026-12-06).

A class like ``text-[#6d76a0]`` is a colour the theme cannot reach: Settings ->
Appearance changes the palette and the page keeps its own copy. The audit
counted 121 such classes; News and the X Feed, two public pages, wrote out the
palette's own values and now take them from ``theme.THEME["palette"]``.

Each file below may hold at most its count, and the count may only fall. A new
colour belongs in ``pages/options/theme.py`` as a token, or in
``config/theme.toml`` if an operator should be able to change it.
"""
import ast
import pathlib
import re

WEBGUI = pathlib.Path(__file__).resolve().parents[1]
CLASS = re.compile(r"(?<![\w-])[a-z][a-z0-9:/\-]*-\[#[0-9a-fA-F]{3,8}\]")

# Lower a number when you remove a literal; never raise one.
CEILING = {
    "frame.py": 8,
    "main.py": 4,
    "pages/appearance.py": 1,
    "pages/busy.py": 1,
    "pages/desk.py": 3,
    "pages/eod.py": 1,
    "pages/news.py": 9,
    "pages/news_view.py": 1,
    "pages/options/calculator.py": 2,
    "pages/options/checks.py": 1,
    "pages/options/finder_view.py": 1,
    "pages/options/gamma.py": 4,
    "pages/options/income.py": 1,
    "pages/options/overlay.py": 1,
    "pages/options/paper.py": 1,
    "pages/options/scanner.py": 2,
    "pages/options/simulator.py": 2,
    "pages/options/swing.py": 3,
    "pages/options/theme.py": 4,
    "pages/regime_strip.py": 35,
    "pages/session_clock.py": 4,
    "pages/structure.py": 4,
    "pages/terminal_theme.py": 16,
    "pages/trade_overview.py": 2,
    "pages/xfeed.py": 1,
    "pages/xfeed_parts.py": 13,
    "shell.py": 2,
}


def _count(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return sum(len(CLASS.findall(node.value)) for node in ast.walk(tree)
               if isinstance(node, ast.Constant) and isinstance(node.value, str))


def test_no_file_holds_more_literal_hex_classes_than_its_ceiling():
    over = []
    for path in sorted(WEBGUI.rglob("*.py")):
        if "tests" in path.parts:
            continue
        rel = path.relative_to(WEBGUI).as_posix()
        n = _count(path)
        if n > CEILING.get(rel, 0):
            over.append(f"{rel}: {n} > {CEILING.get(rel, 0)}")
    assert over == []


def test_every_ceiling_is_still_tight():
    """A ceiling above what its file holds would let a literal back in."""
    loose = [f"{rel}: {CEILING[rel]} > {_count(WEBGUI / rel)}" for rel in CEILING
             if (WEBGUI / rel).is_file() and _count(WEBGUI / rel) < CEILING[rel]]
    assert loose == []


def test_the_public_news_and_x_pages_use_the_palette():
    for rel in ("pages/news.py", "pages/xfeed_parts.py", "pages/xfeed.py"):
        text = (WEBGUI / rel).read_text(encoding="utf-8")
        for hexv in ("#6d76a0", "#8891ab", "#eef1f6", "#c7cee6", "#0f1428", "#1c2340"):
            assert f"[{hexv}]" not in text, (rel, hexv)
