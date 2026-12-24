"""The panels under Dealer Positioning's two charts as Plotly figures: the hedge
strip, the gravity well and the ridge plot (``gamma_plot``).

Design: docs/plans/2026-12-24-plotly-charts-design.md.
"""
import datetime as dt
import json

import pytest

from pages.options import gamma, gamma_plot


def _named(fig):
    return {t["name"]: t for t in fig["data"]}


# --- hedge strip ------------------------------------------------------------------

ROWS = [(ts, 100.0 + i / 10, None, None, None, 0, {100.0: {"net": 1.0 + i}})
        for i, ts in enumerate((10, 20, 30, 40))]
FORWARD = {"ts": [45, 120], "spot": 100.0,
           "call": {"100.0": [5.0, 6.0]}, "put": {"100.0": [0.0, 0.0]},
           "cone": {"mid": [100.0, 100.0], "up": [100.5, 100.8], "down": [99.5, 99.2]}}


def test_the_strip_draws_each_side_in_billions_in_its_own_colour():
    rows = [{"ts": 1, "hedge_pressure": 1.5e9}, {"ts": 2, "hedge_pressure": -2.5e9},
            {"ts": 3, "hedge_pressure": 3.0e9}]
    named = _named(gamma_plot.hedge_figure(rows, ["09:30", "09:31", "09:32"]))
    buy, sell = named["Dealers buy"], named["Dealers sell"]
    assert (buy["type"], buy["x"], buy["y"]) == ("bar", [0, 2], [1.5, 3.0])
    assert (sell["x"], sell["y"]) == ([1], [-2.5])
    assert buy["marker"]["color"] == gamma.HEDGE_BUY_COLOR
    assert sell["marker"]["color"] == gamma.HEDGE_SELL_COLOR
    assert sell["hovertext"] == ["09:31 · Hedge -2.50B"]


def test_the_strip_sits_under_the_heatmaps_own_columns():
    """A minute with no reading is skipped by the store, so a bar is placed by
    its time, and the projected afternoon is part of the axis."""
    times = gamma.heatmap_categories(ROWS, FORWARD)
    heat = gamma_plot.heatmap_figure(ROWS, forward=FORWARD)
    hedge = gamma_plot.hedge_figure([{"ts": 40, "hedge_pressure": 1e9}], times,
                                    col_ts=[r[0] for r in ROWS])
    assert hedge["layout"]["xaxis"]["range"] == heat["layout"]["xaxis"]["range"]
    assert _named(hedge)["Dealers buy"]["x"] == [3]
    for side in ("l", "r"):
        assert hedge["layout"]["margin"][side] == heat["layout"]["margin"][side] == 0


@pytest.mark.parametrize("rows", [[], None, [{"ts": 1, "hedge_pressure": None}]])
def test_a_strip_with_no_reading_is_blank(rows):
    fig = gamma_plot.hedge_figure(rows, [])
    assert fig["data"] == [] and "range" not in fig["layout"]["xaxis"]


# --- gravity well -----------------------------------------------------------------

WELL = {"spot": 103.0, "strike_count": 5, "gex": {
    90.0: {"net": -4.0}, 95.0: {"net": 0.0}, 100.0: {"net": 10.0},
    105.0: {"net": 2.0}, 110.0: {"net": -6.0}}}


@pytest.fixture
def linear(monkeypatch):
    """The plain height, so a figure reads as the nets it is built from."""
    monkeypatch.setattr(gamma._heat_cfg, "well_height", lambda: "linear")


def _well(spot=103.0, **kw):
    return gamma_plot.well_figure(gamma.well_points(WELL, spot), spot, **kw)


def test_the_ground_is_a_valley_below_zero_and_a_hill_above(linear):
    named = _named(_well())
    valley, hill = named["Valley"], named["Hill"]
    assert all(y <= 0 for y in valley["y"] if y is not None)
    assert all(y >= 0 for y in hill["y"] if y is not None)
    assert dict(zip(valley["x"], valley["y"]))[100.0] == -10.0
    assert dict(zip(hill["x"], hill["y"]))[110.0] == 6.0
    assert valley["fill"] == hill["fill"] == "tozeroy"
    assert (valley["fillcolor"], hill["fillcolor"]) == (gamma.WELL_VALLEY_FILL,
                                                        gamma.WELL_HILL_FILL)
    assert (valley["line"]["color"], hill["line"]["color"]) == (gamma.POS_COLOR,
                                                                gamma.NEG_COLOR)


def test_the_ground_reads_its_real_net_gamma(linear):
    valley = _named(_well())["Valley"]
    said = dict(zip(valley["x"], valley["hovertext"]))
    assert said[100.0] == "Strike 100.00 · net gamma 10"
    assert said[106.25] == "Strike 106.25 · net gamma 0"        # where it crosses


def test_price_is_a_ball_on_the_ground_pointing_downhill(linear):
    named = _named(_well())
    ball, low = named["Price"], named["Low point"]
    assert ball["x"] == [103.0] and ball["y"] == [pytest.approx(-5.2)]
    assert ball["text"] == [chr(0x2190) + " 100.00"]
    assert (low["x"], low["y"]) == ([100.0], [-10.0])


def test_at_the_low_point_there_is_no_arrow_and_no_second_marker():
    named = _named(_well(100.0))
    assert named["Price"]["text"] == [""] and "Low point" not in named


def test_no_ball_off_the_ground_or_on_ground_with_no_shape():
    points = gamma.well_points(WELL, 103.0)
    assert "Price" not in _named(gamma_plot.well_figure(points, 500.0))
    flat = [(90.0, 0.0, 0.0), (100.0, 0.0, 0.0), (110.0, 0.0, 0.0)]
    assert "Price" not in _named(gamma_plot.well_figure(flat, 100.0))
    assert gamma_plot.well_figure([], None)["data"] == []


def test_the_well_marks_zero_gamma_and_a_flip_that_is_on_the_ground():
    def lines(**kw):
        return {n["text"]: s for n, s in zip(_well(**kw)["layout"]["annotations"],
                                             _well(**kw)["layout"]["shapes"])}
    both = lines(flip=96.0)
    assert both["zero gamma"]["y0"] == 0 and both["Gamma flip 96.00"]["x0"] == 96.0
    for flip in (None, 500.0, "x"):
        assert list(lines(flip=flip)) == ["zero gamma"]


def test_the_wells_title_says_when_the_height_is_not_in_proportion(monkeypatch):
    for scale, said in (("root", True), ("linear", False)):
        monkeypatch.setattr(gamma._heat_cfg, "well_height", lambda s=scale: s)
        assert ("square-root height" in _well()["layout"]["title"]["text"]) is said


# --- ridge plot -------------------------------------------------------------------

def _ridge_rows(minutes=65):
    """One reading a minute from 08:30: strike 100 grows and 95 is a steady -5."""
    t0 = int(dt.datetime(2026, 10, 9, 8, 30).timestamp())
    return [(t0 + 60 * i, 100.0 + 0.01 * i, None, None, None, 0,
             {95.0: {"net": -5.0}, 100.0: {"net": 10.0 + i}, 105.0: {"net": 2.0}})
            for i in range(minutes)]


def _model():
    return gamma.ridge_model(_ridge_rows(), "net", 90.0, 110.0)[0]


def _ridges(fig):
    return [t for t in fig["data"] if t["name"] != "Price"]


def test_ridges_are_drawn_earliest_first_so_now_is_in_front():
    fig = gamma_plot.ridge_figure(_model())
    assert list(dict.fromkeys(t["name"] for t in _ridges(fig))) == [
        "08:30", "09:00", "09:30", "09:34"]
    assert fig["data"][-1]["name"] == "Price"


def test_a_ridge_is_coloured_by_sign_and_meets_its_baseline_where_it_changes():
    front = {t["line"]["color"]: t for t in _ridges(gamma_plot.ridge_figure(_model()))
             if t["name"] == "09:34"}
    above, below = front[gamma.POS_COLOR], front[gamma.NEG_COLOR]
    assert (above["fillcolor"], below["fillcolor"]) == (gamma.RIDGE_ABOVE_FILL,
                                                        gamma.RIDGE_BELOW_FILL)
    assert above["fill"] == "toself" and above["hoveron"] == "points"
    assert max(below["x"]) == min(above["x"]) and 95.0 < min(above["x"]) < 100.0
    cross = min(above["x"])
    assert {y for x, y in zip(above["x"], above["y"]) if x == cross} == {0.0}


def test_a_ridge_reads_its_time_strike_and_real_value():
    said = [h for t in _ridges(gamma_plot.ridge_figure(_model())) if t["name"] == "09:34"
            for h in t["hovertext"] if h]
    assert sorted(said) == ["09:34 · strike 100.00 · 74", "09:34 · strike 105.00 · 2",
                            "09:34 · strike 95.00 · -5"]


def test_two_runs_of_one_sign_are_two_shapes():
    ridge = {"ts": 0, "baseline": 0.0, "spot": None,
             "points": [(1.0, 0.0, 1.0, 1.0), (2.0, 0.0, 1.0, -1.0), (3.0, 0.0, 1.0, 1.0)],
             "zones": [(1.5, 1), (2.5, -1), (None, 1)]}
    above = next(t for t in _ridges(gamma_plot.ridge_figure([ridge]))
                 if t["line"]["color"] == gamma.POS_COLOR)
    assert above["x"].count(None) == 1 and above["connectgaps"] is False


def test_each_baseline_carries_its_time_and_price_is_a_dot_on_it():
    fig = gamma_plot.ridge_figure(_model())
    assert [(n["y"], n["text"]) for n in fig["layout"]["annotations"]] == [
        (3.0, "08:30"), (2.0, "09:00"), (1.0, "09:30"), (0.0, "09:34")]
    assert all(s["layer"] == "below" for s in fig["layout"]["shapes"])
    dots = _named(fig)["Price"]
    assert dots["y"] == [3.0, 2.0, 1.0, 0.0]
    assert dots["x"][0] == 100.0 and dots["x"][-1] == pytest.approx(100.64)


def test_the_ridge_axis_fits_what_is_drawn_and_lets_one_tower_run_off():
    ridges = _model()
    top = max(p[2] for r in ridges for p in r["points"])
    assert gamma_plot.ridge_figure(ridges)["layout"]["yaxis"]["range"] == [
        -0.4, pytest.approx(top + 0.4)]
    tower = [dict(r, points=[(k, lo, lo + 99.0, v) for k, lo, _hi, v in r["points"]])
             for r in ridges]
    overlap = gamma._heat_cfg.ridge()["overlap"]
    assert gamma_plot.ridge_figure(tower)["layout"]["yaxis"]["range"][1] == pytest.approx(
        3.0 + gamma.RIDGE_HEADROOM * overlap + 0.4)


def test_the_ridge_title_says_what_is_drawn(monkeypatch):
    def title(*a):
        return gamma_plot.ridge_figure([], *a)["layout"]["title"]["text"]
    assert "every 30 min" in title("GEX") and "square-root height" in title("GEX")
    assert "calls" in title("GEX", "call")
    monkeypatch.setattr(gamma._heat_cfg, "ridge", lambda: {
        "every_min": 15, "overlap": 3.0, "height": "linear"})
    assert title("Charm").startswith("Charm by strike") and "every 15 min" in title("Charm")
    assert "square-root" not in title("Charm")


# --- the two share one strike axis --------------------------------------------------

def test_the_well_and_the_ridge_plot_put_a_strike_in_the_same_place():
    """They are stacked (the owner, 2026-10-10), so the axis is the bars' window
    exactly, even when no ridge reaches its edges."""
    well = _well()["layout"]
    ridge = gamma_plot.ridge_figure(_model(), window=(90.0, 110.0))["layout"]
    assert well["xaxis"]["range"] == ridge["xaxis"]["range"] == [90.0, 110.0]
    for side in ("l", "r"):
        assert well["margin"][side] == ridge["margin"][side] > 0
    assert "range" not in gamma_plot.ridge_figure([])["layout"]["xaxis"]


def test_the_panels_can_be_sent_as_json_and_write_to_nothing():
    ridges, points = _model(), gamma.well_points(WELL, 103.0)
    before = json.dumps([ridges, points])
    for fig in (gamma_plot.ridge_figure(ridges), gamma_plot.well_figure(points, 103.0)):
        json.dumps(fig, allow_nan=False)
    assert json.dumps([ridges, points]) == before
