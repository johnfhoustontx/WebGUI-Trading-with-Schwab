"""How Dealer Positioning puts its Plotly charts on the page: the shared strike
range, the crosshair, the press-and-hold hover, the panels' look."""
import inspect
import ast
import pathlib

import pytest

from pages.options import gamma, gamma_plot
from pages.options import gamma_heat as gh

SRC = pathlib.Path(gamma.__file__).read_text(encoding="utf-8")


def _render_src():
    fn = next(n for n in ast.parse(SRC).body
              if isinstance(n, ast.FunctionDef) and n.name == "render")
    return ast.get_source_segment(SRC, fn)


# --- the shared strike range -----------------------------------------------------

@pytest.mark.parametrize("lo, hi, step, want", [
    (5894.0, 6056.0, 5.0, (5887.5, 6062.5)),   # off the ladder: out to it, plus half
    (5900.0, 6050.0, 5.0, (5897.5, 6052.5)),   # on it already: just the half rows
    (412.5, 420.0, 2.5, (411.25, 421.25)),
])
def test_the_range_holds_every_outer_row_whole(lo, hi, step, want):
    """Plotly draws exactly the range it is given. A range ending ON the outer
    strike would cut that strike's row, and its bar, in half."""
    assert gh.row_range(lo, hi, lo if lo % step == 0 else 5900.0, step) == pytest.approx(want)


def test_no_ladder_leaves_the_range_as_given():
    assert gh.row_range(1.0, 2.0, 0.0, 0.0) == [1.0, 2.0]
    assert gh.row_range(1.0, 2.0, None, 1.0) == [1.0, 2.0]


def test_the_spot_frame_holds_its_outer_offsets_whole():
    assert gh.spot_frame_range(5.0, 10) == pytest.approx([-52.5, 52.5])


def test_the_page_hands_both_panels_one_range():
    lo, hi = gamma.heat_yrange([5900.0, 5905.0, 5910.0], 5905.0, [5904.0, 5906.0],
                               "strike", 10)
    assert lo == pytest.approx(5892.5) and hi == pytest.approx(5917.5)
    assert _render_src().count("yrange=yr") == 2


# --- the crosshair ---------------------------------------------------------------

def test_the_crosshair_reads_the_two_panels_and_their_margins():
    js = gamma_plot.crosshair_js()
    assert ".gamma-bars" in js and ".gamma-heat" in js
    assert "gamma-hedge" not in js              # its height is dollars, not a strike
    assert "highcharts" not in js
    assert f"MT={gamma_plot.PLOT_MARGIN_TOP}" in js
    assert f"MB={gamma_plot.PLOT_MARGIN_BOTTOM}" in js


# --- press and hold --------------------------------------------------------------

def test_the_heatmaps_hover_shows_only_while_the_button_is_held():
    css = gamma_plot.press_css()
    assert ".gamma-heat .hoverlayer { visibility: hidden; }" in css
    assert "body.gamma-held .gamma-heat .hoverlayer { visibility: visible; }" in css


def test_the_press_never_reaches_plotly():
    """Plotly stops answering the pointer while it thinks a drag is on, so the
    press is caught on the way down and goes no further."""
    js = gamma_plot.press_js()
    assert "stopPropagation" in js and "'mousedown'" in js and "'mouseup'" in js
    assert js.count(",true)") >= 2              # both on the capture phase


# --- the page --------------------------------------------------------------------

def test_the_page_makes_no_highcharts_chart():
    for name in ("gamma.py", "gamma_shared_fig.py"):
        src = (pathlib.Path(gamma.__file__).parent / name).read_text(encoding="utf-8")
        assert "ui.highchart(" not in src
        assert "chart?.reflow" not in src


def test_the_panels_carry_the_classes_their_look_and_scripts_find_them_by():
    src = _render_src()
    for name in ("BARS_CLASS", "HEAT_CLASS", "HEDGE_CLASS"):
        assert f"gamma_plot.{name}" in src or f"_plot.{name}" in src
    assert "_plot.install()" in src


# --- a narrow screen -------------------------------------------------------------

GEX = {"spot": 450.0, "strike_count": 2, "gex": {
    448.0: {"call": 100.0, "put": -40.0, "net": 60.0},
    450.0: {"call": 200.0, "put": -250.0, "net": -50.0}}}
_EDGES = ("t", "b")


def test_a_narrow_title_is_smaller_and_breaks_at_its_dots():
    fig = {"data": [], "layout": {**gamma_plot.plot_kit.layout(
        100, title="Gamma by time · Size · change since open"), "shapes": []}}
    out = gamma_plot.narrow(fig)["layout"]
    assert out["title"]["text"] == "Gamma by time<br>Size<br>change since open"
    assert out["title"]["font"]["size"] < fig["layout"]["title"]["font"]["size"]
    assert out["margin"]["t"] >= 14 * 3          # room for its lines


def test_narrow_bars_give_their_width_to_the_bars():
    """A quarter of a phone is 80 px: strike labels would take all of it, and the
    heatmap beside them names the same levels at the same heights."""
    fig = gamma_plot.bar_figure(GEX, 450.0, flip=449.0, mode="size")
    out = gamma_plot.narrow_bars(fig)["layout"]
    assert out["margin"]["l"] <= 10 and out["yaxis"]["showticklabels"] is False
    assert out["annotations"] == [] and len(out["shapes"]) == 2
    assert out["title"]["text"] == "Gamma<br>by strike"
    assert not out["yaxis"].get("title") and not out["xaxis"].get("title")


def test_a_narrow_pair_still_shares_one_strike_axis():
    kw = {"yrange": [447.0, 451.0], "mode": "size", "show": "open"}
    rows = [("09:30", 450.0, None, None, None, 0, GEX["gex"]),
            ("09:31", 450.0, None, None, None, 0, GEX["gex"])]
    bars = gamma_plot.narrow_bars(gamma_plot.bar_figure(GEX, 450.0, **kw))["layout"]
    heat = gamma_plot.narrow(gamma_plot.heatmap_figure(rows, "GEX", **kw))["layout"]
    assert [bars["margin"][e] for e in _EDGES] == [heat["margin"][e] for e in _EDGES]
    assert [heat["margin"][e] for e in _EDGES] == [
        gamma_plot.PLOT_MARGIN_TOP, gamma_plot.PLOT_MARGIN_BOTTOM]
    assert bars["yaxis"]["range"] == heat["yaxis"]["range"]


def test_the_narrow_versions_never_write_to_the_shared_figure():
    import copy
    fig = gamma_plot.bar_figure(GEX, 450.0, flip=449.0)
    before = copy.deepcopy(fig)
    gamma_plot.narrow(fig)
    gamma_plot.narrow_bars(fig)
    assert fig == before


class _Resize:
    def __init__(self, width):
        self.args = {"width": width, "height": 680}


def test_the_page_repaints_only_when_the_width_crosses_the_line():
    painted = []
    fit = gamma.NarrowFit.__new__(gamma.NarrowFit)
    fit.on, fit.repaint = False, lambda: painted.append(fit.on)
    for width in (1200, 900, 340, 345, 1200):
        fit.resized(_Resize(width))
    assert painted == [True, False]
    fit.resized(_Resize(0))                     # a hidden page measures nothing
    assert painted == [True, False]


def test_the_browser_watches_the_chart_row_itself():
    """Quasar's own observer reads the row before the page is laid out: 217 px for a
    1369 px row (seen 2026-12-24), and a desktop drew the phone's charts."""
    js = gamma_plot.width_js()
    assert ".gamma-xhair-row" in js and "new ResizeObserver" in js
    assert f"emitEvent('{gamma_plot.WIDTH_EVENT}'" in js
    assert js in gamma_plot.page_js()
    # Read once at the start too: a browser drawing no frames calls no observer.
    assert js.index("send();") < js.index("new ResizeObserver")
    src = inspect.getsource(gamma.NarrowFit.__init__)
    assert "ui.on(_plot.WIDTH_EVENT, guard(self.resized))" in src


def test_a_wide_page_draws_the_figure_it_was_given():
    fit = gamma.NarrowFit.__new__(gamma.NarrowFit)
    fig = gamma_plot.bar_figure(GEX, 450.0)
    fit.on = False
    assert fit.bars(fig) is fig and fit.other(fig) is fig
    fit.on = True
    assert fit.bars(fig) == gamma_plot.narrow_bars(fig)
    assert fit.other(fig) == gamma_plot.narrow(fig)


def test_every_figure_the_page_draws_has_a_narrow_version():
    """The hedge strip has no title, so there is none to shorten (it raised, and
    the phone page lost its heatmap, 2026-12-24)."""
    hedge = gamma_plot.hedge_figure([{"ts": 1, "hedge_pressure": 1e9}], ["09:30"], col_ts=[1])
    assert gamma_plot.narrow(hedge) == hedge


def test_a_narrow_title_ends_above_the_plot():
    """The well's title is three lines on a phone and its level labels start at the
    top of the plot, so the last line must end before it."""
    well = gamma_plot.well_figure([(90.0, 2.0, -4.0), (100.0, -1.0, 1.0)], 95.0)
    out = gamma_plot.narrow(well)["layout"]
    title = out["title"]
    lines = title["text"].count("<br>") + 1
    assert lines >= 2
    # Hung from the top edge: left to itself Plotly centres the FIRST line.
    assert (title["y"], title["yanchor"], title["yref"]) == (1, "top", "container")
    # The pad is where a broken title's first BASELINE goes (measured), so it holds
    # that line's height; the rest and the last line's tails end above the plot.
    size, pad = title["font"]["size"], title["pad"]["t"]
    assert pad >= size
    assert out["margin"]["t"] >= pad + (lines - 1) * size * 1.3 + 3


@pytest.mark.parametrize("args", [None, [1, 2], "x", 5, {}, {"width": "wide"}, {"width": None}])
def test_a_malformed_width_is_ignored(args):
    """On the public site this message comes from any visitor's browser."""
    painted = []
    fit = gamma.NarrowFit.__new__(gamma.NarrowFit)
    fit.on, fit.repaint = False, lambda: painted.append(1)
    event = _Resize(0)
    event.args = args
    fit.resized(event)
    assert painted == [] and fit.on is False
