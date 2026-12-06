"""Hand-built controls, headings, panels and sizes may only become rarer (audit
UI-09, UI-10, UI-11/12, UI-18/20/21).

The kit has one treatment for each: ``kit.tip``, ``kit.switch``,
``kit.expansion``, the field builders, ``kit.link``, ``kit.card``,
``kit.section_title(level=)``, the ``kit.slot_*`` snippets for a table slot
string, and the theme's text scale (``theme.TEXT_STEPS``). Every raw use left
when the audit was fixed is held here at a count per file that may only FALL:
a page that converts one lowers its entry in the same commit, and a new file
starts at zero. The count is not the goal; the direction is.

``ui_kit.py`` is exempt: it is where the raw calls live.
"""
import ast
import collections
import pathlib
import re

from pages.options import theme

WEBGUI = pathlib.Path(__file__).resolve().parents[1]
KIT = "pages/ui_kit.py"

_FIELDS = {"select", "input", "number"}
_RAW = {"switch": "switch", "expansion": "expansion", "link": "link", "card": "card",
        **{f: "field" for f in _FIELDS}}
_SLOT = re.compile(r"<q-(btn|badge|tooltip)\b")
_HEADING = re.compile(
    r"font-(?:semibold|bold)[^\"']*\btext-(?:base|lg|xl|h6|subtitle1|\[(?:15|16)px\])"
    r"|\btext-(?:base|lg|xl|h6|subtitle1|\[(?:15|16)px\])[^\"']*font-(?:semibold|bold)")
_SIZE = re.compile(r"text-\[(\d+(?:\.\d+)?)px\]")


def _files():
    for path in sorted(WEBGUI.rglob("*.py")):
        rel = path.relative_to(WEBGUI).as_posix()
        if "tests" in path.parts or "__pycache__" in path.parts or rel == KIT:
            continue
        yield rel, path.read_text(encoding="utf-8")


def measure():
    """``{file: {kind: count}}`` for every file with a raw use."""
    out = {}
    for rel, src in _files():
        c = collections.Counter()
        tree = ast.parse(src)
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                attr = n.func.attr
                is_ui = isinstance(n.func.value, ast.Name) and n.func.value.id == "ui"
                if attr == "tooltip":
                    c["tooltip"] += 1                 # ui.tooltip(...) and el.tooltip(...)
                elif is_ui and attr in _RAW:
                    c[_RAW[attr]] += 1
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                c["slot"] += len(_SLOT.findall(n.value))
        for line in src.splitlines():
            c["heading"] += len(_HEADING.findall(line))
            for px in _SIZE.findall(line):
                v = float(px)
                if v < theme.DISPLAY_MIN_PX and v not in theme.TEXT_STEPS and v != theme.TITLE_PX:
                    c["off_scale"] += 1
        counts = {k: v for k, v in sorted(c.items()) if v}
        if counts:
            out[rel] = counts
    return out


def test_no_half_pixel_or_sub_scale_text():
    """The six half-pixel sizes and 9 px went to the scale's nearest step."""
    found = [f"{rel}: {m}" for rel, src in _files()
             for m in _SIZE.findall(src) if float(m) < min(theme.TEXT_STEPS)
             or float(m) != int(float(m))]
    assert found == []


def test_the_scale_is_five_steps():
    assert len(theme.TEXT_STEPS) == 5 and list(theme.TEXT_STEPS) == sorted(theme.TEXT_STEPS)
    assert theme.TITLE_PX < theme.DISPLAY_MIN_PX


def test_raw_uses_only_fall():
    now = measure()
    grew = {f: {k: (v, CEILING.get(f, {}).get(k, 0))
                for k, v in kinds.items() if v > CEILING.get(f, {}).get(k, 0)}
            for f, kinds in now.items()}
    grew = {f: d for f, d in grew.items() if d}
    assert not grew, ("build these through pages/ui_kit.py: {file: {kind: (now, ceiling)}} "
                      f"{grew}")


def test_the_ceiling_is_not_slack():
    """A count that fell must lower its entry, or the list stops describing the code."""
    now = measure()
    slack = {f: {k: (now.get(f, {}).get(k, 0), v) for k, v in kinds.items()
                 if now.get(f, {}).get(k, 0) < v}
             for f, kinds in CEILING.items()}
    slack = {f: d for f, d in slack.items() if d}
    assert not slack, f"lower these entries to the new count: {slack}"


_RADIUS = re.compile(r"rounded-\[(\d+(?:\.\d+)?)px\]")
# Twelve corner radii in use (the audit counted 19 across every unit); a new
# one is a new look. Lower this as panels move onto kit.card.
RADII_MAX = 12


def test_no_new_corner_radius():
    radii = {m for _rel, src in _files() for m in _RADIUS.findall(src)}
    assert len(radii) <= RADII_MAX, sorted(radii, key=float)


# Measured 2026-12-06, when the audit's batch 18 landed. Lower only.
CEILING = {
    "frame.py": {"link": 5, "tooltip": 3},
    "pages/blog.py": {"slot": 2},
    "pages/config_editor.py": {"expansion": 1, "field": 10, "heading": 1, "switch": 1, "tooltip": 2},
    "pages/console_cards.py": {"tooltip": 1},
    "pages/console_regime.py": {"off_scale": 1},
    "pages/desk.py": {"link": 2, "tooltip": 4},
    "pages/eod.py": {"link": 1},
    "pages/idea_review.py": {"link": 1},
    "pages/manuals.py": {"heading": 1},
    "pages/market.py": {"off_scale": 1, "tooltip": 2},
    "pages/model_health.py": {"expansion": 1},
    "pages/news.py": {"field": 1, "heading": 1, "link": 2, "tooltip": 8},
    "pages/options/calc_live.py": {"expansion": 1},
    "pages/options/calculator.py": {"expansion": 1, "field": 6, "tooltip": 2},
    "pages/options/captured.py": {"slot": 3, "tooltip": 1},
    "pages/options/checks_table.py": {"slot": 2},
    "pages/options/detail.py": {"card": 1, "heading": 2, "tooltip": 1},
    "pages/options/entry_panel.py": {"field": 1, "heading": 1, "off_scale": 1},
    "pages/options/finder_live.py": {"heading": 1},
    "pages/options/flow.py": {"expansion": 1, "slot": 2},
    "pages/options/gamma.py": {"expansion": 1, "field": 12, "switch": 4, "tooltip": 16},
    "pages/options/income.py": {"slot": 1},
    "pages/options/leg_editor.py": {"field": 11, "tooltip": 3},
    "pages/options/matrix.py": {"slot": 6},
    "pages/options/paper.py": {"slot": 2},
    "pages/options/portfolio.py": {"heading": 1, "slot": 1},
    "pages/options/rescue.py": {"slot": 1, "tooltip": 1},
    "pages/options/scalp.py": {"expansion": 2, "heading": 9, "link": 2, "slot": 5},
    "pages/options/scanner.py": {"slot": 6, "tooltip": 1},
    "pages/options/sim_live.py": {"heading": 1, "tooltip": 2},
    "pages/options/simulator.py": {"heading": 3, "tooltip": 4},
    "pages/options/swing.py": {"expansion": 1, "field": 8, "heading": 1, "slot": 3},
    "pages/portfolio.py": {"expansion": 2, "slot": 5, "tooltip": 1},
    "pages/regime_strip.py": {"tooltip": 1},
    "pages/send_order.py": {"heading": 1},
    "pages/sentiment.py": {"expansion": 1},
    "pages/sentiment_bullbear.py": {"expansion": 1, "off_scale": 1},
    "pages/sentiment_momentum.py": {"expansion": 2, "tooltip": 2},
    "pages/sentiment_rotation.py": {"off_scale": 2},
    "pages/settings.py": {"switch": 10, "tooltip": 1},
    "pages/status.py": {"card": 1, "link": 1},
    "pages/symbol.py": {"link": 1, "tooltip": 1},
    "pages/terminate.py": {"field": 1, "heading": 1},
    "pages/trade_board.py": {"heading": 1, "off_scale": 1},
    "pages/trade_overview.py": {"heading": 2, "off_scale": 1, "tooltip": 1},
    "pages/trade_plan_screen.py": {"off_scale": 1},
    "pages/trade_shell.py": {"tooltip": 1},
    "pages/xfeed.py": {"field": 4, "link": 1},
    "pages/xfeed_parts.py": {"link": 7, "off_scale": 2, "tooltip": 3},
}
