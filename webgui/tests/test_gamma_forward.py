"""The heat map's projected afternoon on the page: the service's band, a mark
every few minutes, turned into one history-shaped row a minute
(``gamma_heat.forward_series``), and the payload reader (``gamma.history_forward``).

Design: docs/plans/2026-10-23-heatmap-full-session-forward-design.md
"""
import pytest

from pages.options import gamma, gamma_plot
from pages.options import gamma_heat as gh

T0 = 1_761_228_000                     # a whole minute (epoch seconds)


def _band(**over):
    band = {"ts": [T0 + 20, T0 + 300, T0 + 600], "times": ["x"] * 3, "spot": 100.0,
            "call": {"100.0": [10.0, 20.0, 40.0], "105.0": [1.0, 1.0, 1.0]},
            "put": {"100.0": [-4.0, -4.0, -10.0], "105.0": [0.0, 0.0, 0.0]},
            "cone": {"mid": [100.0] * 3, "up": [100.0, 101.0, 102.0],
                     "down": [100.0, 99.0, 98.0]}}
    band.update(over)
    return band


def test_rows_start_the_minute_after_the_last_collected_and_end_at_the_last_mark():
    rows = gh.forward_series(_band(), T0 + 5)["rows"]
    assert [r[0] for r in rows] == [T0 + 60 * i for i in range(1, 11)]
    assert rows[0][1] == 100.0 and rows[0][2:6] == (None, None, None, None)


def test_minutes_between_marks_are_interpolated_side_by_side():
    rows = gh.forward_series(_band(), T0)["rows"]
    at = {r[0]: r[6] for r in rows}
    # T0+180 is 160/280 of the way from the first mark (T0+20) to the second.
    w = 160 / 280
    assert at[T0 + 180][100.0]["call"] == pytest.approx(10.0 + 10.0 * w)
    assert at[T0 + 180][100.0]["put"] == pytest.approx(-4.0)
    assert at[T0 + 180][100.0]["net"] == pytest.approx(6.0 + 10.0 * w)
    assert at[T0 + 300][100.0] == {"call": 20.0, "put": -4.0, "net": 16.0}
    assert at[T0 + 600][100.0] == {"call": 40.0, "put": -10.0, "net": 30.0}
    assert at[T0 + 420][100.0]["call"] == pytest.approx(28.0)     # 120/300 of 20 -> 40


def test_strike_keys_come_back_as_floats():
    rows = gh.forward_series(_band(), T0)["rows"]
    assert set(rows[0][6]) == {100.0, 105.0}


def test_a_gap_at_a_mark_is_a_gap_not_a_zero():
    band = _band(call={"100.0": [10.0, None, 40.0]}, put={"100.0": [0.0, 0.0, 0.0]})
    at = {r[0]: r[6] for r in gh.forward_series(band, T0)["rows"]}
    assert 100.0 not in at[T0 + 120]
    assert 100.0 not in at[T0 + 420]


def test_the_cone_follows_the_minutes():
    out = gh.forward_series(_band(), T0)
    assert len(out["up"]) == len(out["down"]) == len(out["rows"])
    assert out["up"][-1] == 102.0 and out["down"][-1] == 98.0
    assert gh.forward_series(_band(cone=None), T0)["up"] == [None] * 10


def test_without_a_collected_row_the_band_starts_at_its_first_whole_minute():
    rows = gh.forward_series(_band(), None)["rows"]
    assert rows[0][0] == T0 + 60


def test_a_collected_row_past_the_band_leaves_nothing():
    assert gh.forward_series(_band(), T0 + 900)["rows"] == []


@pytest.mark.parametrize("junk", [None, "x", {}, {"ts": []}, {"ts": ["a"], "call": {}, "put": {}},
                                  {"ts": [T0], "call": "x", "put": {}}])
def test_junk_is_an_empty_band(junk):
    assert gh.forward_series(junk, T0) == {"rows": [], "up": [], "down": []}


# ── the whole session on the page ──────────────────────────────────────

def _session():
    """Ten collected minutes (T0 … T0+540) at strikes 98/100/102, strike 100's
    net equal to its column, and a band from T0+600 to T0+900 that carries strike
    100 from 20 to 50 (so T0+780 reads 38) and adds a strike 104 the collected
    rows never had."""
    rows = []
    for i in range(10):
        grid = {98.0: {"call": 1.0, "put": -3.0, "net": -2.0},
                100.0: {"call": float(i) + 1.0, "put": -1.0, "net": float(i)},
                102.0: {"call": 2.0, "put": -1.0, "net": 1.0}}
        rows.append((T0 + 60 * i, 100.0, None, None, None, 0, grid))
    band = {"ts": [T0 + 600, T0 + 900], "spot": 100.0,
            "call": {"98.0": [1.0, 1.0], "100.0": [20.0, 50.0], "102.0": [2.0, 2.0],
                     "104.0": [3.0, 3.0]},
            "put": {"98.0": [-3.0, -3.0], "100.0": [0.0, 0.0], "102.0": [-1.0, -1.0],
                    "104.0": [0.0, 0.0]},
            "cone": {"mid": [100.0, 100.0], "up": [100.0, 103.0], "down": [100.0, 97.0]}}
    return rows, band


def test_the_categories_are_the_heatmaps_columns():
    rows, band = _session()
    fig = gamma_plot.heatmap_figure(rows, "GEX", yrange=[96.0, 106.0], forward=band)
    assert gamma.heatmap_categories(rows, band) == fig["layout"]["meta"]["times"]
    assert len(fig["data"][0]["x"]) == len(gamma.heatmap_categories(rows, band)) == 16


def test_history_forward_is_the_payloads_band_for_the_same_symbol_only():
    band = _band()
    payload = {"symbol": "SPY", "view": "GEX", "rows": [], "forward": band}
    assert gamma.history_forward(payload, "SPY") is band
    assert gamma.history_forward(payload, "spy") is band
    assert gamma.history_forward(payload, None) is band
    assert gamma.history_forward(payload, "QQQ") is None
    assert gamma.history_forward({"symbol": "SPY", "forward": None}, "SPY") is None
    assert gamma.history_forward(None, "SPY") is None
