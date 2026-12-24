"""The Dealer Positioning heatmap as a Plotly figure (``gamma_plot.heatmap_figure``).

Design: docs/plans/2026-12-24-plotly-charts-design.md.
"""
import json
from urllib.parse import unquote

import pytest

from pages.options import gamma, gamma_heat as gh, gamma_plot

T0 = 1_766_500_200
YR = [95.0, 105.0]


def _draw(rows, view="GEX", **kw):
    return gamma_plot.heatmap_figure(rows, view, **{"yrange": YR, **kw})


def _named(fig):
    return {t["name"]: t for t in fig["data"]}


def _cells(fig):
    """``{(column, strike): value}`` of the cells drawn; a gap is left out."""
    h = fig["data"][0]
    return {(x, y): v for y, row in zip(h["y"], h["z"])
            for x, v in zip(h["x"], row) if v is not None}


def _levels(fig):
    """``{label: value}`` of the lines across the strike axis."""
    return {n["text"]: n["y"] for n in fig["layout"]["annotations"] if n["yref"] == "y"}


def _dividers(fig):
    return [s["x0"] for s in fig["layout"]["shapes"] if s.get("xref") == "x"]


def _rows(minutes=2, spot=100.0):
    return [(T0 + 60 * i, spot + 0.2 * i, None, None, None, 0,
             {99.0: {"net": 5.0 + i}, 100.0: {"net": -3.0 + i / 10}, 101.0: {"net": 4.0 + i}})
            for i in range(minutes)]


def _forward():
    """Two projected minutes after ``_rows(2)``."""
    return {"ts": [T0 + 120, T0 + 180], "spot": 100.0,
            "call": {"99.0": [5.0, 6.0], "100.0": [-8.0, -12.0], "101.0": [4.0, 3.0]},
            "put": {"99.0": [0.0, 0.0], "100.0": [0.0, 0.0], "101.0": [0.0, 0.0]},
            "cone": {"mid": [100.0, 100.0], "up": [100.5, 100.8], "down": [99.5, 99.2]}}


def _sided_rows():
    return [("09:30", 100.0, None, None, None, 0,
             {99.0: {"call": 2.0, "put": -8.0, "net": -6.0},
              100.0: {"call": 50.0, "put": -50.0, "net": 0.0},
              101.0: {"call": 9.0, "put": -1.0, "net": 8.0}}),
            ("09:31", 100.0, None, None, None, 0,
             {99.0: {"call": 2.0, "put": -9.0, "net": -7.0},
              100.0: {"call": 55.0, "put": -55.0, "net": 0.0},
              101.0: {"call": 9.0, "put": -2.0, "net": 7.0}})]


LOCK = {"minutes": 1, "net": 123.0, "call": 77.0, "put": 55.0, "size": 200.0}


# --- the grid -------------------------------------------------------------------

def test_the_grid_is_sent_as_rows_of_strikes_over_column_numbers():
    fig = _draw(_rows())
    h = fig["data"][0]
    assert h["type"] == "heatmap" and h["name"] == "net"
    assert h["x"] == [0, 1] and h["y"] == [99.0, 100.0, 101.0]
    assert h["z"] == [[5.0, 6.0], [-3.0, -2.9], [4.0, 5.0]]
    assert h["showscale"] is False and h["hoverongaps"] is False


def test_the_colours_are_the_palette_and_even_about_zero():
    h = _draw(_rows())["data"][0]
    assert h["colorscale"] == [list(s) for s in gamma.HEAT_STOPS]
    assert h["zmin"] == -h["zmax"] < 0


@pytest.mark.parametrize("blend", ["fast", "best"])
def test_the_blend_is_the_one_asked_for(blend):
    assert _draw(_rows(), blend=blend)["data"][0]["zsmooth"] == blend


def test_the_blend_comes_from_the_config_when_none_is_given(monkeypatch):
    monkeypatch.setattr(gamma_plot._heat_cfg, "blend", lambda: "best")
    assert _draw(_rows())["data"][0]["zsmooth"] == "best"


def test_a_session_with_no_usable_cell_draws_an_empty_grid():
    """2026-10-19: Schwab sent no Greeks, so every strike dropped. The price
    line still draws."""
    rows = [(T0 + 60 * i, 6900.0, None, None, None, 0.0,
             {6900.0: {"call": 0, "put": 0, "net": 0}}) for i in range(5)]
    fig = gamma_plot.heatmap_figure(rows)
    h = fig["data"][0]
    assert h["x"] == [] and h["y"] == [] and h["z"] == [] and "zsmooth" not in h
    assert _named(fig)["Spot"]["y"] == [6900.0] * 5


def test_no_rows_at_all_draw_nothing_and_do_not_raise():
    fig = gamma_plot.heatmap_figure([], contours={"steps": 2, "min_columns": 0,
                                                  "max_points": 50})
    assert [t["name"] for t in fig["data"]] == ["net"]
    assert "range" not in fig["layout"]["xaxis"]


def test_an_uneven_ladder_is_sent_as_an_even_grid():
    grid = {k: {"net": k / 10} for k in (100.0, 105.0, 110.0, 120.0, 130.0)}
    rows = [(T0 + 60 * i, 110.0, None, None, None, 0, grid) for i in range(2)]
    h = gamma_plot.heatmap_figure(rows, yrange=(100, 130))["data"][0]
    assert h["y"] == [100.0, 105.0, 110.0, 115.0, 120.0, 125.0, 130.0]
    assert all(v is not None for row in h["z"] for v in row)


def test_only_the_strikes_on_screen_are_sent_and_set_the_scale():
    rows = [(T0, 100.0, None, None, None, 0,
             {10.0: {"net": 7}, 100.0: {"net": 5}, 190.0: {"net": -9}})]
    h = _draw(rows, "Charm")["data"][0]
    assert h["y"] == [100.0] and h["zmax"] == 5
    assert gamma_plot.heatmap_figure(rows, "Charm")["data"][0]["y"] == [10.0, 100.0, 190.0]


def test_nothing_is_written_to_the_shared_rows():
    for rows, forward in ((_sided_rows(), None), (_rows(), _forward())):
        before = json.dumps([rows, forward], sort_keys=True)
        for mode in gh.VALUES:
            for show in gh.SHOWS:
                for frame in gh.FRAMES:
                    _draw(rows, mode=mode, show=show, frame=frame, half=2, forward=forward,
                          change_window_min=1, smooth={"minutes": 2.0, "strikes": 0.6})
        assert json.dumps([rows, forward], sort_keys=True) == before


# --- the axes and the plot box ----------------------------------------------------

def test_every_minute_is_one_whole_slot_and_the_strike_range_is_the_bars():
    lay = _draw(_rows())["layout"]
    assert lay["xaxis"]["range"] == [-0.5, 1.5]
    assert lay["yaxis"]["range"] == YR and lay["yaxis"]["showticklabels"] is False
    assert lay["xaxis"]["fixedrange"] is True and lay["yaxis"]["fixedrange"] is True
    assert lay["margin"] == {"l": 0, "r": 0, "t": gamma_plot.PLOT_MARGIN_TOP,
                             "b": gamma_plot.PLOT_MARGIN_BOTTOM}


def test_the_time_labels_fall_on_the_clock_and_do_not_crowd():
    rows = [(T0 + 60 * i, 100.0, None, None, None, 0, {100.0: {"net": 1.0}})
            for i in range(390)]
    lay = _draw(rows)["layout"]
    texts = lay["xaxis"]["ticktext"]
    assert 8 <= len(texts) <= 16
    assert all(t.endswith((":00", ":30")) for t in texts)
    assert [lay["meta"]["times"][i] for i in lay["xaxis"]["tickvals"]] == texts


def test_few_columns_are_all_labelled_even_when_a_time_is_only_text():
    rows = [("a", 100.0, None, None, None, 0, {100.0: {"net": 1.0}}),
            ("b", 100.0, None, None, None, 0, {100.0: {"net": 1.0}})]
    assert _draw(rows)["layout"]["xaxis"]["ticktext"] == ["a", "b"]


def test_the_wash_is_stretched_behind_the_cells_and_the_plot_is_framed():
    lay = _draw(_rows())["layout"]
    (image,) = lay["images"]
    assert image["layer"] == "below" and image["sizing"] == "stretch"
    for _pos, colour in gamma._wash_background()["stops"]:
        assert colour in unquote(image["source"])
    frame = next(s for s in lay["shapes"] if s["type"] == "rect")
    assert frame["line"]["color"] == gamma.PANEL_BORDER


# --- words ------------------------------------------------------------------------

def test_the_title_and_the_hover_name_the_value():
    net, size = _draw(_sided_rows()), _draw(_sided_rows(), mode="size")
    assert net["layout"]["title"]["text"] == "Gamma intraday (strike × time)"
    assert size["layout"]["title"]["text"] == "Gamma intraday (strike × time) · Size"
    assert net["data"][0]["hovertemplate"] == (
        "%{customdata} · Strike %{y:,.2f} · net %{z:,.0f}<extra></extra>")
    assert "· size %{z:,.0f}" in size["data"][0]["hovertemplate"]
    assert net["data"][0]["customdata"] == [["09:30", "09:31"]] * 2


def test_a_smoothed_cell_says_so_when_it_is_read():
    smooth = {"minutes": 2.0, "strikes": 0.0}
    assert "smoothed" not in _draw(_rows())["data"][0]["hovertemplate"]
    for scale in ("adaptive", "share"):
        tip = _draw(_rows(), smooth=smooth, scale=scale)["data"][0]["hovertemplate"]
        assert tip.endswith("(smoothed)<extra></extra>")


# --- scale ------------------------------------------------------------------------

def test_a_locked_scale_uses_the_lock_of_the_value_drawn():
    def top(**kw):
        return _draw(_sided_rows(), lock=LOCK, **kw)["data"][0]["zmax"]
    assert top(scale="locked") == 123.0
    assert top(scale="locked", mode="size") == 200.0
    assert top(scale="adaptive") != 123.0
    assert (_draw(_sided_rows(), scale="locked", lock=None)
            == _draw(_sided_rows(), scale="adaptive"))


def test_share_draws_each_cell_as_a_percentage_of_its_column():
    fig = _draw(_sided_rows(), mode="size", scale="share")
    # Column 0 holds sizes 10, 100 and 10: the middle strike is 100/120 of it.
    assert _cells(fig)[(0, 100.0)] == pytest.approx(100 * 100 / 120)
    assert "%{z:.1f}% of column" in fig["data"][0]["hovertemplate"]


def test_the_legend_is_told_the_scale():
    legend = {}
    _draw(_sided_rows(), scale="locked", lock=LOCK, legend=legend)
    assert legend == {"zmax": 123.0, "mode": "net", "scale": "locked"}
    assert _draw(_sided_rows(), legend={}) == _draw(_sided_rows())


# --- change views -----------------------------------------------------------------

def _change_rows():
    """Strike 100 grows, 101 is flat and nets to zero, 102 appears third."""
    def cell(call, put):
        return {"call": call, "put": put, "net": call + put}
    grids = [{100.0: cell(10.0, -4.0), 101.0: cell(5.0, -5.0)},
             {100.0: cell(12.0, -4.0), 101.0: cell(5.0, -5.0)},
             {100.0: cell(15.0, -5.0), 101.0: cell(5.0, -5.0), 102.0: cell(3.0, -1.0)},
             {100.0: cell(20.0, -5.0), 101.0: cell(5.0, -5.0), 102.0: cell(4.0, -1.0)}]
    return [(60 * i, 100.0, None, None, None, 0, g) for i, g in enumerate(grids)]


def test_change_since_open_leaves_a_strike_with_no_basis_blank():
    fig = _draw(_change_rows(), show="open")
    cells = {k: v for k, v in _cells(fig).items() if k[1] in (100.0, 102.0)}
    assert cells == {(0, 100.0): 0.0, (1, 100.0): 2.0, (2, 100.0): 4.0, (3, 100.0): 9.0}
    assert fig["layout"]["title"]["text"].endswith("· change since open")
    assert "net change %{z" in fig["data"][0]["hovertemplate"]


def test_change_over_a_window_is_measured_back_by_minutes():
    fig = _draw(_change_rows(), show="window", change_window_min=1)
    cells = {k: v for k, v in _cells(fig).items() if k[1] in (100.0, 102.0)}
    assert cells == {(1, 100.0): 2.0, (2, 100.0): 2.0, (3, 100.0): 5.0, (3, 102.0): 1.0}
    assert fig["layout"]["title"]["text"].endswith("· change over 1 min")


def test_a_change_of_another_value_names_both_and_uses_its_lock():
    fig = _draw(_change_rows(), mode="call", show="open", scale="locked", lock=LOCK)
    assert _cells(fig)[(3, 100.0)] == 10.0
    assert fig["layout"]["title"]["text"].endswith("· Calls · change since open")
    assert fig["data"][0]["zmax"] == LOCK["call"]


# --- the spot frame ---------------------------------------------------------------

FRAME = {"frame": "spot", "half": 3, "yrange": [-3.5, 3.5]}
LEVELS = {"flip": [98.0, 98.0, 98.0], "call_wall": [105.0, 105.0, 104.0],
          "put_wall": [95.0, None, 95.0]}


def _frame_rows():
    """net = 5 + (strike - spot): the same at one distance in every column."""
    return [(i, s, None, None, None, 0,
             {float(k): {"call": 10.0 + k - s, "put": -5.0, "net": 5.0 + k - s}
              for k in range(90, 111)}) for i, s in enumerate((100.0, 101.0, 102.0))]


def test_the_spot_frame_draws_each_column_around_its_own_spot():
    fig = _draw(_frame_rows(), **FRAME)
    assert fig["data"][0]["y"] == [-3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0]
    for col in range(3):
        assert _cells(fig)[(col, 0.0)] == pytest.approx(5.0)
        assert _cells(fig)[(col, 3.0)] == pytest.approx(8.0)
    assert fig["layout"]["title"]["text"] == "Gamma intraday (distance from spot × time)"
    tip = fig["data"][0]["hovertemplate"]
    assert "%{y:.2f} from spot" in tip and "Strike" not in tip


def test_the_spot_frame_draws_price_as_a_flat_line_that_still_reads_its_price():
    named = _named(_draw(_frame_rows(), spot_style="candle", spot_interval=1, **FRAME))
    assert named["Spot"]["y"] == [0.0, 0.0, 0.0] and "Spot candles" not in named
    assert named["Spot"]["hovertext"][1].endswith("· Spot 101.00")


def test_the_spot_frame_measures_tracks_and_levels_from_spot():
    fig = _draw(_frame_rows(), levels=LEVELS, show_tracks=True, spot=102.0, flip=100.5,
                walls=[104.0, 99.0], projected_flip=101.0, balanced=[103.0], **FRAME)
    named = _named(fig)
    assert named["Flip track"]["y"] == [-2.0, -3.0, -4.0]            # each column's own spot
    assert named["Put wall track"]["y"] == [-5.0, None, -7.0]
    assert _levels(fig) == {"Gamma flip 100.50": -1.5, "Proj. flip 101.00": -1.0,
                            "Call wall 104.00": 2.0, "Put wall 99.00": -3.0,
                            "Balanced 103.00": 1.0}


def test_a_change_in_the_spot_frame_is_taken_per_strike_first():
    fig = _draw(_change_rows(), show="open", frame="spot", half=1, yrange=[-1.5, 1.5])
    assert _cells(fig)[(3, 0.0)] == 9.0


# --- price, tracks and levels -----------------------------------------------------

def test_the_price_line_has_a_dark_halo_under_it():
    fig = _draw(_rows())
    names = [t["name"] for t in fig["data"]]
    assert names.index("Spot halo") == names.index("Spot") - 1
    halo, spot = _named(fig)["Spot halo"], _named(fig)["Spot"]
    assert halo["y"] == spot["y"] == [100.0, 100.2]
    assert halo["line"]["width"] > spot["line"]["width"]
    assert spot["line"]["color"] == gamma.PRICE_LINE and halo["hoverinfo"] == "skip"


@pytest.mark.parametrize("style,kind", [("candle", "candlestick"), ("ohlc", "ohlc")])
def test_the_bar_styles_are_real_price_bars_in_price_colours(style, kind):
    rows = [(T0 + 60 * i, s, None, None, None, 0, {100.0: {"net": 1.0}})
            for i, s in enumerate([100.0, 102.0, 101.0, 99.0, 103.0, 104.0])]
    named = _named(_draw(rows, spot_style=style, spot_interval=3))
    bars = named["Spot candles"]
    assert bars["type"] == kind and "Spot" not in named and "Spot halo" not in named
    assert [bars[k] for k in ("x", "open", "high", "low", "close")] == [
        [1, 4], [100.0, 101.0], [102.0, 104.0], [100.0, 99.0], [101.0, 104.0]]
    assert bars["increasing"]["line"]["color"] == gamma.UP_COLOR
    assert bars["decreasing"]["line"]["color"] == gamma.DOWN_COLOR


def test_a_gap_in_a_level_track_keeps_later_points_in_their_column():
    fig = _draw(_rows(3), levels={"flip": [99.0, None, 99.5]}, show_tracks=True)
    track = _named(fig)["Flip track"]
    assert track["x"] == [0, 1, 2] and track["y"] == [99.0, None, 99.5]
    assert track["line"]["shape"] == "hv" and track["connectgaps"] is False
    assert track["line"]["color"] == gamma.FLIP_COLOR


def test_the_tracks_follow_their_switch_in_both_frames():
    for kw in ({}, FRAME):
        off = _named(_draw(_frame_rows(), levels=LEVELS, **kw))
        assert not [n for n in off if n.endswith("track")]


def test_the_levels_run_across_the_heatmap_coloured_by_side():
    fig = _draw(_rows(), spot=100.0, walls=[None, "x", 104.0, 97.0], flip=99.5,
                projected_flip=100.5, balanced=[None, True, 101.0])
    assert _levels(fig) == {"Gamma flip 99.50": 99.5, "Proj. flip 100.50": 100.5,
                            "Call wall 104.00": 104.0, "Put wall 97.00": 97.0,
                            "Balanced 101.00": 101.0}
    colours = {s["y0"]: s["line"]["color"] for s in fig["layout"]["shapes"]
               if s.get("yref") == "y"}
    assert colours == {99.5: gamma.FLIP_COLOR, 100.5: gamma.PROJ_FLIP_COLOR,
                       104.0: gamma.CALL_WALL_COLOR, 97.0: gamma.PUT_WALL_COLOR,
                       101.0: gamma.BALANCED_COLOR}
    assert _levels(_draw(_rows(), flip="x")) == {}


# --- the projected afternoon --------------------------------------------------------

def test_the_session_runs_on_through_the_projected_minutes():
    fig = _draw(_rows(), forward=_forward())
    lay, named = fig["layout"], _named(fig)
    assert lay["xaxis"]["range"] == [-0.5, 3.5]
    assert lay["meta"] == {"times": gamma.heatmap_categories(_rows(), _forward()),
                           "observed": 2}
    assert _cells(fig)[(3, 100.0)] == -12.0
    assert (named["EM up"]["x"], named["EM up"]["y"]) == ([2, 3], [100.5, 100.8])
    assert (named["EM down"]["x"], named["EM down"]["y"]) == ([2, 3], [99.5, 99.2])
    assert named["Spot"]["y"] == [100.0, 100.2, 100.0, 100.0]       # flat past now
    assert _dividers(fig) == [1.5]
    assert "now" in [n["text"] for n in lay["annotations"]]


def test_without_a_projection_there_is_no_divider_and_no_cone():
    fig = _draw(_rows())
    assert _dividers(fig) == [] and not [n for n in _named(fig) if n.startswith("EM")]


def test_candles_and_tracks_stop_at_now():
    named = _named(_draw(_rows(), forward=_forward(), spot_style="candle", spot_interval=1,
                         levels={"flip": [99.0, 99.0]}, show_tracks=True))
    assert named["Spot candles"]["x"] == [0, 1] and named["Flip track"]["x"] == [0, 1]


def _session():
    """Ten collected minutes and a band from T0+600 to T0+900 that carries
    strike 100 from 20 to 50 and adds a strike 104 the rows never had."""
    rows = [(T0 + 60 * i, 100.0, None, None, None, 0,
             {98.0: {"call": 1.0, "put": -3.0, "net": -2.0},
              100.0: {"call": float(i) + 1.0, "put": -1.0, "net": float(i)},
              102.0: {"call": 2.0, "put": -1.0, "net": 1.0}}) for i in range(10)]
    band = {"ts": [T0 + 600, T0 + 900], "spot": 100.0,
            "call": {"98.0": [1.0, 1.0], "100.0": [20.0, 50.0], "102.0": [2.0, 2.0],
                     "104.0": [3.0, 3.0]},
            "put": {"98.0": [-3.0, -3.0], "100.0": [0.0, 0.0], "102.0": [-1.0, -1.0],
                    "104.0": [0.0, 0.0]},
            "cone": {"mid": [100.0, 100.0], "up": [100.0, 103.0], "down": [100.0, 97.0]}}
    return rows, band


@pytest.mark.parametrize("view", ["GEX", "Charm", "DEX", "Vanna"])
@pytest.mark.parametrize("mode", list(gh.VALUES))
@pytest.mark.parametrize("show", list(gh.SHOWS))
@pytest.mark.parametrize("frame,scale", [("strike", "adaptive"), ("strike", "share"),
                                         ("spot", "adaptive"), ("strike", "locked")])
def test_every_view_and_control_draws_the_projected_minutes(view, mode, show, frame, scale):
    rows, band = _session()
    fig = _draw(rows, view, yrange=[96.0, 106.0], forward=band, mode=mode, show=show,
                frame=frame, scale=scale, half=3, change_window_min=5, lock={mode: 9.0})
    assert fig["data"][0]["x"] == list(range(16))
    assert any(x >= 10 for x, _y in _cells(fig))


def test_a_projected_change_is_measured_back_by_real_minutes():
    """T0+780 (column 13) less T0+480 (column 8): 38 - 8."""
    rows, band = _session()
    fig = _draw(rows, yrange=[96.0, 106.0], forward=band, show="window", change_window_min=5)
    assert _cells(fig)[(13, 100.0)] == pytest.approx(30.0)


def test_a_strike_only_the_projection_holds_is_a_gap_before_now():
    rows, band = _session()
    cells = _cells(_draw(rows, yrange=[96.0, 106.0], forward=band))
    assert not any((x, 104.0) in cells for x in range(10))
    assert all((x, 104.0) in cells for x in range(10, 16))


def test_the_projected_cells_count_toward_an_adaptive_scale():
    rows, band = _session()
    alone = _draw(rows, yrange=[96.0, 106.0])["data"][0]["zmax"]
    assert _draw(rows, yrange=[96.0, 106.0], forward=band)["data"][0]["zmax"] > alone


# --- smoothing ----------------------------------------------------------------------

def _striped_rows(minutes=16):
    """Strike 100 reads 12, 0, 12, 0 … ; 98 and 102 hold steady."""
    rows = []
    for i in range(minutes):
        cells = {98.0: -6.0, 100.0: 12.0 if i % 2 == 0 else 0.0001, 102.0: 4.0}
        rows.append((60 * i, 100.0, None, None, None, 0,
                     {k: {"call": max(v, 0.0) + 0.05, "put": min(v, 0.0) - 0.05, "net": v}
                      for k, v in cells.items()}))
    return rows


def test_smoothing_averages_the_cells_drawn():
    def strike(fig, k):
        return fig["data"][0]["z"][fig["data"][0]["y"].index(k)]
    raw = _draw(_striped_rows())
    smooth = _draw(_striped_rows(), smooth={"minutes": 2.0, "strikes": 0.0})
    middle = strike(smooth, 100.0)[4:12]
    assert max(strike(raw, 100.0)) - min(strike(raw, 100.0)) > 11.0
    assert max(middle) - min(middle) < 1.0
    assert strike(smooth, 102.0) == pytest.approx(strike(raw, 102.0))


def test_a_smoothed_column_still_shares_out_to_a_whole():
    h = _draw(_striped_rows(), scale="share",
              smooth={"minutes": 2.0, "strikes": 0.6})["data"][0]
    for column in zip(*h["z"]):
        assert sum(abs(v) for v in column) == pytest.approx(100.0)


def test_smoothing_runs_across_now():
    band = {"ts": [960, 1020], "spot": 100.0, "cone": {},
            "call": {"98.0": [1.0, 9.0], "100.0": [40.0, 40.0], "102.0": [5.0, 5.0]},
            "put": {"98.0": [0.0, 0.0], "100.0": [0.0, 0.0], "102.0": [0.0, 0.0]}}
    raw = _cells(_draw(_striped_rows(), forward=band))
    smoothed = _cells(_draw(_striped_rows(), forward=band,
                            smooth={"minutes": 3.0, "strikes": 1.0}))
    assert raw[(16, 100.0)] == 40.0 > smoothed[(16, 100.0)]
    assert smoothed[(15, 100.0)] > raw[(15, 100.0)]


# --- contours -------------------------------------------------------------------------

CONTOURS = {"steps": 2, "min_columns": 0, "max_points": 5000}
TEN = {"minutes": 1, "net": 10.0, "call": 10.0, "put": 10.0, "size": 10.0}


def _band_rows():
    """Four minutes: strike 100 holds +10, strike 98 holds -10, the rest 0.1."""
    cells = {96.0: 0.1, 97.0: 0.1, 98.0: -10.0, 99.0: 0.1, 100.0: 10.0, 101.0: 0.1,
             102.0: 0.1}
    grid = {k: {"call": max(v, 0.0) + 0.05, "put": min(v, 0.0) - 0.05, "net": v}
            for k, v in cells.items()}
    return [(60 * i, 99.0, None, None, None, 0, dict(grid)) for i in range(4)]


def _ys(trace):
    return [y for y in trace["y"] if y is not None]


def test_contours_outline_the_bands_they_belong_to():
    named = _named(_draw(_band_rows(), scale="locked", lock=TEN, contours=CONTOURS))
    above, below = named["Contours above zero"], named["Contours below zero"]
    assert _ys(above) and all(99.0 < y < 101.0 for y in _ys(above))
    assert _ys(below) and all(97.0 < y < 99.0 for y in _ys(below))
    assert None in above["y"] and above["connectgaps"] is False       # lines are broken apart
    assert above["line"]["color"] == gamma.CONTOUR_ABOVE_COLOR
    assert below["line"]["color"] == gamma.CONTOUR_BELOW_COLOR
    assert above["hoverinfo"] == "skip"


def test_contours_follow_the_grid_as_it_is_drawn():
    puts = _named(_draw(_band_rows(), mode="put", scale="locked", lock=TEN,
                        contours=CONTOURS))
    assert "Contours above zero" not in puts and _ys(puts["Contours below zero"])
    # From spot the level-4 line is flat, one strike under price.
    framed = _named(_draw(_frame_rows(), scale="locked", lock={**TEN, "net": 4.0},
                          contours={**CONTOURS, "steps": 1}, **FRAME))
    assert all(y == pytest.approx(-1.0) for y in _ys(framed["Contours above zero"]))
    # Every other minute of strike 100 is over 8; smoothed, none is.
    eight = {"scale": "locked", "lock": {**TEN, "net": 8.0},
             "contours": {**CONTOURS, "steps": 1}}
    assert "Contours above zero" in _named(_draw(_striped_rows(), **eight))
    assert "Contours above zero" not in _named(_draw(
        _striped_rows(), smooth={"minutes": 2.0, "strikes": 0.0}, **eight))


def test_no_contours_with_the_switch_off():
    assert not [n for n in _named(_draw(_band_rows())) if n.startswith("Contours")]


def test_contours_are_dashed_past_now_and_meet_there():
    rows, band = _session()
    named = _named(_draw(rows, yrange=[96.0, 106.0], forward=band,
                         contours={"steps": 3, "min_columns": 0, "max_points": 6000}))
    ahead = [t for n, t in named.items() if n.endswith("(projected)")]
    assert ahead
    for t in ahead:
        assert t["line"]["dash"] == "dash"
        assert min(x for x in t["x"] if x is not None) >= 9.5
    for n, t in named.items():
        if n in ("Contours above zero", "Contours below zero"):
            assert t["line"]["dash"] == "solid"
            assert max(x for x in t["x"] if x is not None) <= 9.5
    cut = [{x for x in t["x"]} for n, t in named.items() if n.startswith("Contours above")]
    assert len(cut) == 1 or all(9.5 in xs for xs in cut)


def test_the_figure_can_be_sent_as_json():
    rows, band = _session()
    json.dumps(_draw(rows, forward=band, contours=CONTOURS, spot_style="ohlc"),
               allow_nan=False)
