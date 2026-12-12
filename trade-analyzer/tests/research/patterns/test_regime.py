"""The four-state market regime: its rules, its confirmation and its causality."""
import numpy as np
import pandas as pd
import pytest

from research.patterns import causal, regime


def test_breadth_counts_only_stocks_with_an_average(make_bars):
    up = make_bars(120, seed=1, drift=0.01, vol=0.001)
    late = make_bars(120, seed=2, drift=-0.01, vol=0.001).iloc[60:]
    b = regime.breadth({"UP": up, "LATE": late}, 50)
    assert np.isnan(b.iloc[10])           # nobody has a 50-day average yet
    assert b.iloc[60] == 100.0            # LATE has only just started
    assert b.iloc[-1] == 50.0             # UP above its average, LATE below


def test_confirm_needs_consecutive_closes():
    raw = pd.Series(["a", "a", "b", "a", "b", "b", "b"])
    out = regime.confirm(raw, 2)
    assert np.isnan(out.iloc[0])
    assert out.iloc[1:].tolist() == ["a", "a", "a", "a", "b", "b"]


def test_confirm_of_one_close_is_the_raw_label():
    raw = pd.Series(["a", "b", "a"])
    assert regime.confirm(raw, 1).tolist() == ["a", "b", "a"]


def test_a_day_with_no_raw_label_has_no_label():
    out = regime.confirm(pd.Series(["a", "a", np.nan, "a", "a"], dtype=object), 2)
    assert out.isna().tolist() == [True, False, True, False, False]


def test_steady_rise_is_trend_up_and_steady_fall_is_trend_down(make_bars, cfg):
    up = make_bars(700, seed=3, drift=0.002, vol=0.004)
    down = make_bars(700, seed=4, drift=-0.002, vol=0.004)
    assert regime.classify(up, {"A": up}, cfg["regime"]).iloc[-1] in (
        "trend_up_quiet", "trend_up_volatile")
    assert regime.classify(down, {"A": down}, cfg["regime"]).iloc[-1] == "trend_down"


@pytest.mark.parametrize("late_vol, label", [
    (0.0005, "trend_up_quiet"), (0.012, "trend_up_volatile")])
def test_volatility_splits_the_uptrend(make_bars, cfg, late_vol, label):
    calm = make_bars(700, seed=3, drift=0.003, vol=0.004)
    late = make_bars(30, seed=9, drift=0.003, vol=late_vol)
    idx = calm.copy()
    cols = ["open", "high", "low", "close"]
    idx.iloc[-30:, :4] = late[cols].to_numpy() * idx["close"].iloc[-31] / 100.0
    assert regime.classify(idx, {"A": calm}, cfg["regime"]).iloc[-1] == label


def test_weak_breadth_turns_an_uptrend_into_range(make_bars, cfg):
    idx = make_bars(700, seed=3, drift=0.002, vol=0.004)
    weak = {s: make_bars(700, seed=10 + i, drift=-0.002, vol=0.004)
            for i, s in enumerate("ABCD")}
    assert regime.classify(idx, weak, cfg["regime"]).iloc[-1] == "range"


def test_labels_are_nan_through_the_warm_up(make_bars, cfg):
    f = make_bars(700)
    out = regime.classify(f, {"A": f}, cfg["regime"])
    assert out.iloc[:250].isna().all() and out.iloc[-300:].notna().all()
    assert set(out.dropna()) <= set(regime.LABELS)


def test_regime_is_causal(make_bars, cfg):
    data = {"index": make_bars(700, seed=5),
            "bars": {s: make_bars(700, seed=20 + i) for i, s in enumerate("ABC")}}

    def trunc(d, cut):
        return {"index": causal.truncate_frame(d["index"], cut),
                "bars": causal.truncate_bars(d["bars"], cut)}
    causal.assert_causal(lambda d: regime.classify(d["index"], d["bars"], cfg["regime"]),
                         data, trunc, data["index"].index[300:], cuts=8)
