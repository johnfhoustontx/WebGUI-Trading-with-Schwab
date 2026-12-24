"""Dealer Positioning's Plotly figure builders (``pages/options/gamma_plot.py``).

Design: docs/plans/2026-12-24-plotly-charts-design.md.
"""
import json
import re

import pytest

from pages import plot_kit
from pages.options import gamma, gamma_plot
from pages.options.theme import contrast_ratio

GEX = {"spot": 450.0, "gex": {
    448.0: {"call": 100.0, "put": -40.0, "net": 60.0},
    450.0: {"call": 200.0, "put": -250.0, "net": -50.0},
    452.0: {"call": 30.0, "put": -10.0, "net": 20.0},
}, "strike_count": 3}
# With a 0-DTE book on two of its three strikes.
DRIFT = {**GEX, "hedge_drift_by_strike": {448.0: 15.0, 450.0: -30.0}}
SIDED = {"spot": 100.0, "strike_count": 4, "gex": {
    99.0: {"call": 2.0, "put": -8.0, "net": -6.0},
    100.0: {"call": 50.0, "put": -50.0, "net": 0.0},
    101.0: {"call": 9.0, "put": -1.0, "net": 8.0},
    102.0: {"net": 4.0}}}                          # a cell with no sides stored
LOCK = {"minutes": 1, "net": 123.0, "call": 77.0, "put": 55.0, "size": 200.0}


def _traces(fig):
    return {t["name"]: t for t in fig["data"]}


def _bars(trace):
    """``[(strike, value)]`` of one horizontal bar trace."""
    return list(zip(trace["y"], trace["x"]))


def _labels(fig):
    """``{label: level}`` of the lines across the strike axis."""
    return {n["text"]: n["y"] for n in fig["layout"]["annotations"]}


# --- strike bars ---------------------------------------------------------------

def test_bars_are_horizontal_and_split_by_sign():
    t = _traces(gamma_plot.bar_figure(GEX, 450.0))
    assert _bars(t["Call gamma"]) == [(448.0, 60.0), (452.0, 20.0)]
    assert _bars(t["Put gamma"]) == [(450.0, -50.0)]
    assert all(x["type"] == "bar" and x["orientation"] == "h" for x in t.values())


def test_bars_take_the_operators_two_bar_colours_in_every_view():
    basis = {s: {"net": 0.0, "call": 0.0, "put": 0.0} for s in GEX["gex"]}
    for kw in ({}, {"mode": "size"}, {"show": "open", "basis": basis}):
        t = _traces(gamma_plot.bar_figure(GEX, 450.0, **kw))
        assert t["Call gamma"]["marker"]["color"] == gamma.BAR_POS_COLOR, kw
        assert t["Put gamma"]["marker"]["color"] == gamma.BAR_NEG_COLOR, kw


def test_every_bar_is_one_width_and_overlays_its_strike():
    """One explicit width: Plotly otherwise sizes each trace by its own closest
    pair, so a trace holding fewer strikes would draw fatter bars."""
    fig = gamma_plot.bar_figure(DRIFT, 450.0)
    widths = {t["width"] for t in fig["data"]}
    assert len(widths) == 1 and 0 < widths.pop() <= 2.0       # the ladder's step is 2
    assert fig["layout"]["barmode"] == "overlay"


def test_the_strike_axis_hugs_the_bars():
    lo, hi = gamma_plot.bar_figure(GEX, 450.0)["layout"]["yaxis"]["range"]
    assert 440.0 < lo <= 448.0 and 452.0 <= hi < 460.0


def test_an_explicit_strike_range_is_used_exactly_and_cannot_be_dragged():
    axis = gamma_plot.bar_figure(GEX, 450.0, yrange=[400.0, 500.0])["layout"]["yaxis"]
    assert axis["range"] == [400.0, 500.0] and axis["fixedrange"] is True


def test_the_plot_band_is_the_heatmaps():
    m = gamma_plot.bar_figure(GEX, 450.0)["layout"]["margin"]
    assert (m["t"], m["b"]) == (48, 64)
    assert (gamma_plot.PLOT_MARGIN_TOP, gamma_plot.PLOT_MARGIN_BOTTOM) == (48, 64)


def test_no_spot_or_no_book_draws_no_bars_and_does_not_raise():
    for data, spot in ((GEX, None), ({}, 450.0), (None, 450.0), (None, None)):
        assert gamma_plot.bar_figure(data, spot)["data"] == []


def test_levels_are_drawn_across_the_bars_with_their_labels():
    fig = gamma_plot.bar_figure(SIDED, 100.0, walls=[101.0, 99.0], flip=99.5,
                                balanced=[100.0])
    assert _labels(fig) == {"Spot 100.00": 100.0, "Gamma flip 99.50": 99.5,
                            "Call wall 101.00": 101.0, "Put wall 99.00": 99.0,
                            "Balanced 100.00": 100.0}
    dashes = [s["line"]["dash"] for s in fig["layout"]["shapes"]]
    assert dashes == ["solid", "dash", "dot", "dot", "dot"]    # spot, flip, walls, balanced


def test_the_title_names_the_view_and_the_value():
    def title(**kw):
        return gamma_plot.bar_figure(SIDED, 100.0, **kw)["layout"]["title"]["text"]
    assert title() == "Gamma by strike"
    assert title(mode="size") == "Gamma by strike · Size"
    assert title(view="DEX") == "Delta by strike"


def test_the_hover_is_the_strikes_own_words():
    t = _traces(gamma_plot.bar_figure(GEX, 450.0))
    assert t["Put gamma"]["hovertext"] == ["450.00: net -50 (C 200 / P -250)"]
    assert t["Put gamma"]["hoverinfo"] == "text"


def test_size_draws_the_calls_and_the_puts_of_each_strike():
    t = _traces(gamma_plot.bar_figure(SIDED, 100.0, mode="size"))
    assert _bars(t["Call gamma"]) == [(99.0, 2.0), (100.0, 50.0), (101.0, 9.0)]
    assert _bars(t["Put gamma"]) == [(99.0, -8.0), (100.0, -50.0), (101.0, -1.0)]
    assert "Projected close" not in t            # the projected close is a net figure


def test_the_projected_close_is_an_amber_outline_on_top():
    fig = gamma_plot.bar_figure(DRIFT, 450.0, view="DEX")
    last = fig["data"][-1]
    assert last["name"] == "Projected close"
    assert _bars(last) == [(448.0, 75.0), (450.0, -80.0)]
    assert last["marker"]["color"] == "rgba(0,0,0,0)"
    assert last["marker"]["line"]["color"] == gamma.PROJ_FLIP_COLOR


def test_no_zero_dte_book_draws_no_projected_close():
    assert "Projected close" not in _traces(gamma_plot.bar_figure(GEX, 450.0))


def test_a_locked_axis_holds_at_the_lock_and_grows_for_a_larger_bar():
    def rng(data, **kw):
        return gamma_plot.bar_figure(data, 100.0, **kw)["layout"]["xaxis"].get("range")
    assert rng(SIDED, scale="locked", lock=LOCK) == [-123.0, 123.0]
    assert rng(SIDED, scale="locked", lock=LOCK, mode="size") == [-77.0, 77.0]
    big = {"spot": 100.0, "gex": {100.0: {"net": 500.0}}}
    lo, hi = rng(big, scale="locked", lock=LOCK)
    assert hi >= 500.0 and lo == -123.0          # drawn whole, the other side held


def test_an_unlocked_axis_fits_the_bars():
    for kw in ({}, {"scale": "adaptive", "lock": LOCK}, {"scale": "share", "lock": LOCK},
               {"scale": "locked", "lock": None}):
        axis = gamma_plot.bar_figure(SIDED, 100.0, **kw)["layout"]["xaxis"]
        assert "range" not in axis, kw


def test_the_spot_frame_draws_every_bar_and_level_at_its_distance_from_spot():
    fig = gamma_plot.bar_figure(SIDED, 100.0, walls=[101.0], flip=99.0,
                                balanced=[100.0], yrange=[-3.5, 3.5],
                                frame="spot", half=3.5)
    assert sorted(y for t in fig["data"] for y in t["y"]) == [-1.0, 0.0, 1.0, 2.0]
    assert fig["layout"]["yaxis"]["range"] == [-3.5, 3.5]
    assert fig["layout"]["yaxis"]["title"]["text"] == "From spot"
    assert _labels(fig) == {"Spot 100.00": 0.0, "Gamma flip 99.00": -1.0,
                            "Call wall 101.00": 1.0, "Balanced 100.00": 0.0}


def test_the_strike_axis_prints_two_places():
    axis = gamma_plot.bar_figure(SIDED, 100.0)["layout"]["yaxis"]
    assert axis["title"]["text"] == "Strike" and axis["tickformat"] == ".2f"


NOW = {100.0: {"call": 20.0, "put": -5.0, "net": 15.0},
       101.0: {"call": 3.0, "put": -3.0, "net": 0.0},
       102.0: {"call": 9.0, "put": -1.0, "net": 8.0}}
WAS = {100.0: {"call": 10.0, "put": -4.0, "net": 6.0},
       101.0: {"call": 3.0, "put": -3.0, "net": 0.0}}


def test_a_change_view_draws_now_less_the_basis():
    fig = gamma_plot.bar_figure({"gex": NOW}, 100.0, show="open", basis=WAS)
    t = _traces(fig)
    # 102 had nothing at the open, so it has no bar.
    assert _bars(t["Call gamma"]) == [(100.0, 9.0), (101.0, 0.0)]
    assert "Put gamma" not in t
    assert fig["layout"]["title"]["text"] == "Gamma by strike · change since open"
    assert t["Call gamma"]["hovertext"][0] == "100.00: net change +9"


def test_a_change_in_size_is_each_sides_change():
    t = _traces(gamma_plot.bar_figure({"gex": NOW}, 100.0, mode="size",
                                      show="open", basis=WAS))
    assert _bars(t["Call gamma"]) == [(100.0, 10.0), (101.0, 0.0)]
    assert _bars(t["Put gamma"]) == [(100.0, -1.0), (101.0, 0.0)]


def test_a_change_with_nothing_old_enough_draws_no_bars_never_the_level():
    fig = gamma_plot.bar_figure({**DRIFT, "gex": NOW}, 100.0, show="window",
                                change_window_min=30, basis=None)
    assert fig["data"] == []
    assert fig["layout"]["title"]["text"] == "Gamma by strike · change over 30 min"


@pytest.mark.parametrize("mode", ["net", "call", "put", "size"])
def test_the_bars_never_write_to_the_book(mode):
    before = json.dumps(SIDED, sort_keys=True)
    gamma_plot.bar_figure(SIDED, 100.0, mode=mode)
    assert json.dumps(SIDED, sort_keys=True) == before


def test_the_heatmaps_own_keywords_change_nothing_on_the_bars():
    assert (gamma_plot.bar_figure(SIDED, 100.0, smooth={"minutes": 3.0, "strikes": 0.8},
                                  contours={"steps": 3})
            == gamma_plot.bar_figure(SIDED, 100.0))


def _rgb(hexc):
    return ", ".join(str(int(hexc[i:i + 2], 16)) for i in (1, 3, 5))


@pytest.mark.parametrize("panel,pos,neg,across", [
    ("gamma-bars", "BAR_POS_COLOR", "BAR_NEG_COLOR", 'x2="0" y2="1"'),      # lit from above
    ("gamma-hedge", "HEDGE_BUY_COLOR", "HEDGE_SELL_COLOR", 'x2="1" y2="0"')])   # and the left
def test_bars_are_bevelled_across_their_thickness_and_glow(panel, pos, neg, across):
    """Plotly has no bevel and no shadow. A rule finds a bar by the fill Plotly
    wrote on it, so the look survives every redraw."""
    css, defs = gamma_plot.bevel_css(), gamma_plot.bevel_defs()
    for side, name in (("pos", pos), ("neg", neg)):
        hexc = getattr(gamma, name)
        rule = next(r for r in css.splitlines()
                    if f".{panel} " in r and f"rgb({_rgb(hexc)})" in r)
        assert f"url(#{panel}-{side})" in rule and f"drop-shadow(0 0 5px {hexc})" in rule
        grad = defs[defs.index(f'id="{panel}-{side}"'):]
        grad = grad[:grad.index("</linearGradient>")]
        assert across in grad
        assert [c for _pos, c in gamma.bevel_stops(hexc)] == re.findall(
            r'stop-color="(#[0-9a-f]{6})"', grad)


def test_no_gridline_runs_along_the_strikes():
    """A gridline at a wall's strike hides the wall's dotted line under it."""
    axis = gamma_plot.bar_figure(GEX, 450.0)["layout"]["yaxis"]
    assert axis["showgrid"] is False


def _heights(fig):
    """``{label: pixels above the plot's bottom}`` of the level labels."""
    lay = fig["layout"]
    lo, hi = lay["yaxis"]["range"]
    plot_px = lay["height"] - lay["margin"]["t"] - lay["margin"]["b"]
    return {n["text"]: (n["y"] - lo) / (hi - lo) * plot_px + n.get("yshift", 0)
            for n in lay["annotations"] if n["yref"] == "y"}


@pytest.mark.parametrize("frame", ["strike", "spot"])
def test_close_levels_have_readable_labels_in_both_panels(frame):
    """2026-12-24, SPX at the close: a wall each side of price, 5 points apart,
    and the flip between them printed on top of each other."""
    spot = 7430.93
    yr = [-110.0, 110.0] if frame == "spot" else [7322.5, 7542.5]
    kw = {"walls": [7435.0, 7430.0], "flip": 7434.52, "yrange": yr, "frame": frame}
    data = {"spot": spot, "gex": {7430.0: {"net": 1.0}, 7435.0: {"net": 2.0}}}
    rows = [(1_700_000_000 + 60 * i, spot, None, None, None, 0, data["gex"])
            for i in range(2)]
    bar_fig = gamma_plot.bar_figure(data, spot, **kw)
    heat_fig = gamma_plot.heatmap_figure(rows, "GEX", spot=spot, half=22,
                                         projected_flip=7434.0, **kw)
    bars, heat = _heights(bar_fig), _heights(heat_fig)
    # A wall's colour is the heat's own, and a moved label can sit on another line.
    assert all(n["bgcolor"] == gamma_plot.LABEL_BACK
               for f in (bar_fig, heat_fig) for n in f["layout"]["annotations"])
    assert len(bars) == 4 and len(heat) == 4
    for placed in (bars, heat):
        ys = sorted(placed.values())
        assert all(b - a >= plot_kit.LABEL_PX - 0.2 for a, b in zip(ys, ys[1:])), placed


@pytest.mark.parametrize("colour", ["#0000ff", "#ff0000", "#800080", "#800000", "#000000"])
def test_a_dark_level_colour_is_lightened_for_its_label_only(monkeypatch, colour):
    monkeypatch.setattr(gamma, "CALL_WALL_COLOR", colour)
    fig = gamma_plot.bar_figure(GEX, 450.0, walls=[452.0])
    note = next(n for n in fig["layout"]["annotations"] if n["text"].startswith("Call"))
    assert contrast_ratio(note["font"]["color"], gamma_plot.LABEL_BASE) >= 4.5
    line = next(s for s in fig["layout"]["shapes"] if s["y0"] == 452.0)
    assert line["line"]["color"] == colour


def test_a_level_colour_that_reads_already_is_kept():
    fig = gamma_plot.bar_figure(GEX, 450.0)
    assert fig["layout"]["annotations"][0]["font"]["color"] == gamma.SPOT_COLOR
