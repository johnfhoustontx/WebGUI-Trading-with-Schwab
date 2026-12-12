"""Per-stock trend features and the ``aligned_long`` flag."""
import pytest

from research.patterns import causal, trend

COLUMNS = ["above_50", "above_200", "stack_up", "rs_spy", "rs_sector", "dist_atr",
           "atr", "aligned_long"]


def test_a_strong_riser_against_a_flat_index_is_aligned(make_bars, cfg):
    stock = make_bars(500, seed=1, drift=0.003, vol=0.004)
    index = make_bars(500, seed=2, drift=0.0, vol=0.004)["close"]
    out = trend.features(stock, index, None, cfg["trend"])
    assert list(out.columns) == COLUMNS
    last = out.iloc[-1]
    assert bool(last["aligned_long"]) and last["rs_spy"] > 0 and last["dist_atr"] > 0
    assert out["rs_sector"].isna().all()


def test_a_riser_lagging_the_index_is_not_aligned(make_bars, cfg):
    stock = make_bars(500, seed=1, drift=0.002, vol=0.002)
    index = make_bars(500, seed=2, drift=0.004, vol=0.002)["close"]
    last = trend.features(stock, index, None, cfg["trend"]).iloc[-1]
    assert last["above_50"] and last["stack_up"] and not last["aligned_long"]


def test_warm_up_rows_are_never_aligned(make_bars, cfg):
    stock = make_bars(500, seed=1, drift=0.003)
    out = trend.features(stock, make_bars(500, seed=2)["close"], None, cfg["trend"])
    assert not out["aligned_long"].iloc[:199].any()
    assert out["aligned_long"].dtype == bool


def test_a_stock_shorter_than_the_warm_up_is_never_aligned(make_bars, cfg):
    stock = make_bars(40, seed=1, drift=0.01)
    out = trend.features(stock, make_bars(40, seed=2)["close"], None, cfg["trend"])
    assert len(out) == 40 and not out["aligned_long"].any()


def test_a_faller_is_not_aligned(make_bars, cfg):
    stock = make_bars(500, seed=3, drift=-0.003, vol=0.004)
    out = trend.features(stock, make_bars(500, seed=2)["close"], None, cfg["trend"])
    assert not out["aligned_long"].iloc[-1]


def test_trend_is_causal(make_bars, cfg):
    data = {"s": make_bars(500, seed=1), "i": make_bars(500, seed=2)}
    causal.assert_causal(
        lambda d: trend.features(d["s"], d["i"]["close"], d["i"]["close"], cfg["trend"]),
        data, causal.truncate_bars, data["s"].index[300:], cuts=8)


def test_the_falling_trend_is_the_mirror_of_the_rising_one(make_bars, cfg):
    flat = make_bars(600, seed=9, drift=0.0, vol=0.001)["close"]
    tcfg = cfg["trend"]
    down = trend.features(make_bars(600, drift=-0.004, vol=0.004), flat, None, tcfg)
    up = trend.features(make_bars(600, drift=0.004, vol=0.004), flat, None, tcfg)
    assert trend.gate("aligned_short", down, tcfg).iloc[300:].all()
    assert not trend.gate("aligned_short", up, tcfg).any()
    assert trend.gate("aligned_long", up, tcfg).equals(up["aligned_long"])


def test_a_faller_that_beats_a_faster_falling_index_is_not_in_it(make_bars, cfg):
    index = make_bars(600, seed=9, drift=-0.01, vol=0.001)["close"]
    own = trend.features(make_bars(600, drift=-0.004, vol=0.004), index, None, cfg["trend"])
    assert (own["above_50"].iloc[300:] == 0).all()
    assert not trend.gate("aligned_short", own, cfg["trend"]).any()


def test_a_missing_average_is_not_a_fall_and_no_day_is_both(make_bars, cfg):
    index = make_bars(700, seed=9)["close"]
    own = trend.features(make_bars(700, vol=0.02), index, None, cfg["trend"])
    short = trend.gate("aligned_short", own, cfg["trend"])
    assert short.dtype == bool and short.any() and own["aligned_long"].any()
    assert not short.iloc[:cfg["trend"]["slow_ma"] - 1].any()
    assert not (short & own["aligned_long"]).any()


def test_an_unknown_trend_is_an_error(make_bars, cfg):
    own = trend.features(make_bars(300), make_bars(300, seed=1)["close"], None, cfg["trend"])
    with pytest.raises(ValueError):
        trend.gate("aligned_sideways", own, cfg["trend"])


def test_no_column_is_added_to_the_features(make_bars, cfg):
    """Every one of them is written to every ledger, and the old ledgers are pinned."""
    own = trend.features(make_bars(300), make_bars(300, seed=1)["close"], None, cfg["trend"])
    assert list(own.columns) == COLUMNS


def test_the_falling_trend_is_causal(make_bars, cfg):
    frame, index = make_bars(600, vol=0.02), make_bars(600, seed=9)["close"]
    causal.assert_causal(
        lambda f: trend.gate("aligned_short", trend.features(f, index, None, cfg["trend"]),
                             cfg["trend"]),
        frame, causal.truncate_frame, frame.index[250:], cuts=8)
