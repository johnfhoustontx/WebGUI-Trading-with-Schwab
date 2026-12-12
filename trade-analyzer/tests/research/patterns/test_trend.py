"""Per-stock trend features and the ``aligned_long`` flag."""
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
