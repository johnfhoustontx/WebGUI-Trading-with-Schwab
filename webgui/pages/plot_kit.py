"""The Plotly kit: the one place a page makes and updates a Plotly chart.

A page builds its figure as a plain dict, ``{"data": [...], "layout": {...}}``,
in a pure function, and hands it to ``chart`` / ``set_figure``. No ``plotly``
Python package is needed or installed: NiceGUI's element takes the dict and
brings plotly.js (MIT) with it.

⚠ ``CONFIG`` is ONE constant on purpose. NiceGUI redraws in place while the
config is unchanged and rebuilds the whole plot when it is not, so a config
built per figure would throw the in-place redraw away. The kit adds it; a figure
builder never does. ``tests/test_plot_kit.py`` fails on a Plotly element made
anywhere else.

Plotly cannot colour one line by value, so a line that is green above zero and
red below is two traces. ``split_by_sign`` and ``split_by_bands`` are where a
line is cut, once, with the crossing point on both sides so the pieces meet.

Design: docs/plans/2026-12-24-plotly-charts-design.md.
"""
from nicegui.elements.plotly import Plotly

from pages.options.theme import THEME

CONFIG = {"displayModeBar": False, "showSendToCloud": False}

CLEAR = "rgba(0,0,0,0)"
TEXT = "#e6e6e6"                    # the charts' label colour (gamma.FONT)
# The app's own font, by name: Plotly's stylesheet sets Open Sans on its charts,
# so "inherit" would take that.
FAMILY = THEME["typography"]["family"] or "Roboto, system-ui, sans-serif"
GRID, AXIS, ZERO = "#333333", "#555555", "#777777"
SOLID, DASH, SHORT_DASH, DOT = "solid", "dash", "4px,3px", "dot"


def layout(height, *, title=None, margin=None, legend=False) -> dict:
    """The base layout every chart starts from: transparent, light text, no
    legend unless asked."""
    out = {
        "height": height,
        "paper_bgcolor": CLEAR,
        "plot_bgcolor": CLEAR,
        "font": {"color": TEXT, "size": 11, "family": FAMILY},
        "margin": margin or {"l": 48, "r": 12, "t": 32 if title else 12, "b": 36},
        "showlegend": bool(legend),
        "hovermode": "closest",
        "hoverlabel": {"bgcolor": "#222222", "bordercolor": "#444444",
                       "font": {"color": TEXT, "size": 11}, "align": "left"},
        "dragmode": False,
    }
    if title:
        out["title"] = {"text": title, "x": 0.5, "font": {"size": 18, "weight": 700}}
    return out


def axis(title=None, **more) -> dict:
    """A dark axis that cannot be dragged or zoomed; ``more`` overrides."""
    out = {"gridcolor": GRID, "linecolor": AXIS, "zeroline": False,
           "fixedrange": True, "automargin": False}
    if title is not None:
        out["title"] = {"text": title}
    return {**out, **more}


def empty(height) -> dict:
    """A blank dark figure: what an element holds before its first paint."""
    return {"data": [],
            "layout": {**layout(height), "xaxis": {"visible": False},
                       "yaxis": {"visible": False}}}


def _sent(figure) -> dict:
    """What the element is given: a NEW dict, because a figure may be shared by
    several tabs (``gamma_shared_fig``) and must not be written to."""
    return {"data": figure["data"], "layout": figure["layout"], "config": CONFIG}


# NiceGUI's element resizes its plot whenever its box changes, a box that has just
# been hidden included, and Plotly answers that with a rejected promise: one console
# error a hide. Showing the chart again changes its box, so it is resized then.
_HIDDEN_RESIZE = (
    "<script>window.addEventListener('unhandledrejection',(e)=>{"
    "if(String(e.reason&&e.reason.message).startsWith("
    "'Resize must be passed a displayed'))e.preventDefault();});</script>")


def _guard_hidden_resize():
    """Put the guard above on this page, once."""
    from nicegui import context, ui
    if not getattr(context.client, "_plot_kit_guard", False):
        context.client._plot_kit_guard = True
        ui.add_body_html(_HIDDEN_RESIZE)


def chart(figure=None, *, height=300):
    """The Plotly element, full width, holding ``figure`` or a blank one."""
    _guard_hidden_resize()
    return Plotly(_sent(figure or empty(height))).classes("w-full")


def set_figure(element, figure) -> None:
    """Redraw ``element`` with ``figure``, in place. Plotly REPLACES the figure,
    so nothing of the previous one is left behind."""
    element.update_figure(_sent(figure))


def level_line(value, color, *, axis="y", dash=DASH, width=1, text=None):
    """``(shape, annotation)`` for a line across the whole plot at ``value`` on
    ``axis``; the annotation is ``None`` without ``text``."""
    other = "x" if axis == "y" else "y"
    shape = {
        "type": "line", "layer": "above",
        f"{axis}ref": axis, f"{axis}0": value, f"{axis}1": value,
        f"{other}ref": "paper", f"{other}0": 0, f"{other}1": 1,
        "line": {"color": color, "width": width, "dash": dash},
    }
    if text is None:
        return shape, None
    note = {
        "text": text, "showarrow": False,
        "font": {"color": color, "size": 10},
        f"{axis}ref": axis, axis: value,
        f"{other}ref": "paper", other: 1,
        "xanchor": "right" if axis == "y" else "left",
        "yanchor": "bottom" if axis == "y" else "top",
    }
    return shape, note


LABEL_PX = 13                       # one level label's line


def space_labels(notes, axis_range, plot_px):
    """``notes`` (``level_line``'s, on the y axis) moved up or down just far enough
    that none prints over another. New dicts; the lines do not move.

    Labels keep the order of their levels, stay inside the plot, and a crowd is
    centred on its own levels. A level outside ``axis_range`` moves nothing:
    Plotly does not draw its label."""
    if not axis_range or axis_range[1] <= axis_range[0]:
        return notes
    low, high = axis_range
    shown = sorted((i for i, n in enumerate(notes) if low <= n["y"] <= high),
                   key=lambda i: notes[i]["y"])
    wanted = [(notes[i]["y"] - low) / (high - low) * plot_px for i in shown]
    # Less a line for each label under it, a crowd is a run that would fall: it
    # is merged into one block at its mean, and the lines are added back.
    blocks = []                         # [sum, how many]
    for k, px in enumerate(wanted):
        blocks.append([px - k * LABEL_PX, 1])
        while len(blocks) > 1 and (blocks[-2][0] / blocks[-2][1]
                                   > blocks[-1][0] / blocks[-1][1]):
            total, count = blocks.pop()
            blocks[-1][0] += total
            blocks[-1][1] += count
    top = max(0, plot_px - len(shown) * LABEL_PX)
    bases = [min(max(total / count, 0), top) for total, count in blocks
             for _ in range(count)]
    out = list(notes)
    for k, (i, px, base) in enumerate(zip(shown, wanted, bases)):
        shift = round(base + k * LABEL_PX - px, 1)
        if shift:
            out[i] = {**notes[i], "yshift": shift}
    return out


def split_by_bands(xs, ys, bounds):
    """One line cut into ``len(bounds) + 1`` pieces, lowest band first.

    ``bounds`` ascend. Each piece is ``(xs, ys)``; where the line crosses a
    bound, the crossing point is in both neighbours, and separate runs within a
    piece are divided by one ``None``. A ``None`` y ends a run. A stretch lying
    exactly on a bound belongs to the band above it."""
    pieces = [([], []) for _ in range(len(bounds) + 1)]

    def band(y):
        return sum(1 for b in bounds if y >= b)

    def add(k, points):
        px, py = pieces[k]
        if px and (px[-1], py[-1]) == points[0]:
            points = points[1:]
        elif px:
            px.append(None)
            py.append(None)
        for x, y in points:
            px.append(x)
            py.append(y)

    pts = list(zip(xs, ys))
    for i, (x, y) in enumerate(pts):
        if y is None:
            continue
        nxt = pts[i + 1] if i + 1 < len(pts) else None
        if nxt is None or nxt[1] is None:
            if i == 0 or pts[i - 1][1] is None:      # a lone point
                add(band(y), [(x, y)])
            continue
        x2, y2 = nxt
        cuts = sorted(
            ((b - y) / (y2 - y), b) for b in bounds if min(y, y2) < b < max(y, y2))
        stops = [(x, y)] + [(x + t * (x2 - x), b) for t, b in cuts] + [(x2, y2)]
        for a, b in zip(stops, stops[1:]):
            add(band((a[1] + b[1]) / 2), [a, b])
    return pieces


def split_by_sign(xs, ys):
    """``(above, below)`` zero, each ``(xs, ys)``: ``split_by_bands`` at 0."""
    below, above = split_by_bands(xs, ys, [0])
    return above, below
