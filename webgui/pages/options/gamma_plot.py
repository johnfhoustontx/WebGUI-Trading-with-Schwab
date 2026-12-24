"""Dealer Positioning's charts as Plotly figures: pure builders, no NiceGUI.

Each takes the same keywords the page has always used and returns a plain dict,
``{"data": [...], "layout": {...}}``, for ``plot_kit``. What a cell, a bar or a
level IS comes from ``gamma`` and ``gamma_heat``; this module only draws it.

⚠ ``gamma`` imports this module, so ``_g.<name>`` is read inside functions only:
a read while this module loads would find ``gamma`` half built.

Design: docs/plans/2026-12-24-plotly-charts-design.md.
"""
from pages import fmt as _fmt
from pages import plot_kit

from . import gamma as _g
from . import gamma_heat as _heat

# The by-strike bars and the heatmap use the SAME top and bottom margins, so one
# strike is at one height in both. The bottom fits the heatmap's time labels.
PLOT_MARGIN_TOP, PLOT_MARGIN_BOTTOM = 48, 64
_BAR_FILL = 0.92          # a bar's share of its strike's row
_GLOW_PX = 5
# The classes the page puts on the two bar panels, for ``bevel_css``.
BARS_CLASS, HEDGE_CLASS = "gamma-bars", "gamma-hedge"


# --- strike bars -----------------------------------------------------------------

def _bar_trace(name, points, color, width, line_color):
    """One horizontal bar trace from ``[(y, value, hover)]``."""
    return {
        "type": "bar", "orientation": "h", "name": name, "width": width,
        "y": [p[0] for p in points], "x": [p[1] for p in points],
        "marker": {"color": color, "line": {"color": line_color, "width": 1}},
        "hovertext": [p[2] for p in points], "hoverinfo": "text",
        "textposition": "none",
    }


def _level_bars(b, data, mode):
    """``(calls, puts)`` points of the book as it stands."""
    if mode == "size":
        gex = data["gex"]
        rows = list(zip(b["strikes"], b["hovers"]))
        return ([(s, _heat.cell_value(gex[s], "call"), h) for s, h in rows],
                [(s, _heat.cell_value(gex[s], "put"), h) for s, h in rows])
    points = list(zip(b["strikes"], b["nets"], b["hovers"]))
    return [p for p in points if p[1] >= 0], [p for p in points if p[1] < 0]


def _change_bars(b, data, mode, basis):
    """``(calls, puts)`` points of each strike's change since ``basis``. A
    strike the basis does not hold has no bar, and with no basis there are none:
    never the level under a title that says change."""
    pos, neg = [], []
    if not isinstance(basis, dict):
        return pos, neg
    gex = (data or {}).get("gex") or {}
    sides = ("call", "put") if mode == "size" else (mode,)
    for s in b["strikes"]:
        pairs = [(_heat.cell_value(gex.get(s), side), _heat.cell_value(basis.get(s), side))
                 for side in sides]
        if any(now is None or was is None for now, was in pairs):
            continue
        moved = [now - was for now, was in pairs]
        hover = f"{_fmt.strike(s)}: " + " / ".join(
            f"{_heat.VALUES[side].lower()} change {m:+,.0f}"
            for side, m in zip(sides, moved))
        if mode == "size":
            pos.append((s, moved[0], hover))
            neg.append((s, moved[1], hover))
        else:
            (pos if moved[0] >= 0 else neg).append((s, moved[0], hover))
    return pos, neg


def bar_figure(data, spot, view="GEX", walls=None, flip=None, n_side=None, height=680,
               yrange=None, mode="net", balanced=(), scale="adaptive", lock=None,
               frame="strike", half=None, show="level", change_window_min=30,
               basis=None, contours=None, smooth=None):
    """The by-strike bars for one view: strikes up the side, exposure across.

    ``yrange`` is the strike axis, shared with the heatmap. ``mode`` is the
    heatmap's value: Net, Calls and Puts draw one bar a strike, Size draws the
    strike's calls and its puts. ``scale="locked"`` with a ``lock`` holds the
    exposure axis at the lock's extent, widened for a larger bar, so a length
    means one amount all session. ``frame="spot"`` measures strikes and levels
    from ``spot``. ``show`` other than ``"level"`` draws each strike's change
    since ``basis``.

    ``contours``, ``smooth`` and ``half`` are the heatmap's: both builders take
    one set of keywords (``HeatControls.read``), and the bars are never
    averaged."""
    b = _g.bars_from_gex(data, spot, n_side, mode)
    changed = show != "level"
    from_spot = frame == "spot" and _g._is_level(spot)
    origin = spot if from_spot else 0.0
    label = _g._view_label(view)
    yr = yrange if yrange is not None else _g.bar_yrange(b["strikes"], spot)
    # One explicit width: left to itself Plotly sizes each trace by its own
    # closest pair, and a trace with fewer strikes would draw fatter bars.
    gaps = [hi - lo for lo, hi in zip(b["strikes"], b["strikes"][1:]) if hi > lo]
    width = min(gaps, default=1.0) * _BAR_FILL

    if changed:
        pos, neg = _change_bars(b, data, mode, basis)
        projected = []                  # the projected close is a level, not a change
    else:
        pos, neg = _level_bars(b, data, mode)
        # Each strike's net after its own 0-DTE charm drift, as an outline ON the
        # solid bar, so it reads whether it extends past the bar or pulls back.
        projected = [(s, v, f"{_fmt.strike(s)}: projected close {v:,.0f}")
                     for s, v in zip(b["strikes"], b["projected"]) if _g._is_level(v)]

    traces = [
        _bar_trace(name, [(s - origin, v, h) for s, v, h in points], color, width, line)
        for name, points, color, line in (
            ("Call gamma", pos, _g.BAR_POS_COLOR, _g._darker(_g.BAR_POS_COLOR)),
            ("Put gamma", neg, _g.BAR_NEG_COLOR, _g._darker(_g.BAR_NEG_COLOR)),
            ("Projected close", projected, plot_kit.CLEAR, _g.PROJ_FLIP_COLOR))
        if points]

    lines = [plot_kit.level_line(
                a["value"] - origin, a["color"], width=2, text=a["text"],
                dash=plot_kit.SOLID if a["text"].startswith("Spot")
                else plot_kit.DASH if "flip" in a["text"] else plot_kit.DOT)
             for a in _g.line_annotations(spot, flip, walls, balanced)]

    title = f"{label} by strike"
    if mode != "net":
        title += f" · {_heat.VALUES[mode]}"
    if changed:
        title += f" · {_heat.show_suffix(show, change_window_min)}"

    exposure = plot_kit.axis(label, zeroline=True, zerolinecolor=plot_kit.ZERO)
    held = _heat.bar_max(lock, mode) if scale == "locked" else None
    if held:
        values = [v for t in traces for v in t["x"]]
        exposure["range"] = [min([-held, *values]), max([held, *values])]

    return {"data": traces, "layout": {
        **plot_kit.layout(height, title=title, margin={
            "l": 72, "r": 10, "t": PLOT_MARGIN_TOP, "b": PLOT_MARGIN_BOTTOM}),
        "barmode": "overlay",
        "xaxis": exposure,
        "yaxis": plot_kit.axis("From spot" if from_spot else "Strike",
                               range=list(yr), tickformat=".2f",
                               showgrid=False),
        "shapes": [shape for shape, _ in lines],
        "annotations": [note for _, note in lines],
    }}


def _dressed():
    """``(panel class, side, fill, gradient's end)`` for each bevelled bar. The
    strike bars are lit from above and the hedge columns from the left: across
    the bar's thickness either way."""
    down, right = 'x2="0" y2="1"', 'x2="1" y2="0"'
    return ((BARS_CLASS, "pos", _g.BAR_POS_COLOR, down),
            (BARS_CLASS, "neg", _g.BAR_NEG_COLOR, down),
            (HEDGE_CLASS, "pos", _g.HEDGE_BUY_COLOR, right),
            (HEDGE_CLASS, "neg", _g.HEDGE_SELL_COLOR, right))


def bevel_defs():
    """The bevel's gradients, as a hidden SVG for the page body. ``bevel_css``
    points at them by id."""
    grads = "".join(
        f'<linearGradient id="{panel}-{side}" x1="0" y1="0" {end}>'
        + "".join(f'<stop offset="{pos}" stop-color="{c}"/>'
                  for pos, c in _g.bevel_stops(hexc))
        + "</linearGradient>"
        for panel, side, hexc, end in _dressed())
    return ('<svg width="0" height="0" class="absolute" aria-hidden="true">'
            f"<defs>{grads}</defs></svg>")


def bevel_css():
    """The bars' bevel and glow, one rule a line. Plotly draws flat bars with no
    shadow, so a rule finds a bar by the fill Plotly wrote on it: nothing runs
    in the page, and the look survives every redraw."""
    rules = []
    for panel, side, hexc, _end in _dressed():
        r, g, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
        rules.append(f'.{panel} .barlayer path[style*="fill: rgb({r}, {g}, {b})"] '
                     f"{{ fill: url(#{panel}-{side}) !important; "
                     f"filter: drop-shadow(0 0 {_GLOW_PX}px {hexc}); }}")
    return "\n".join(rules)
