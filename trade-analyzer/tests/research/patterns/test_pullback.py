"""The pullback: the first close of a sharp dip, measured by a two-day RSI."""
import numpy as np
import pandas as pd
import pytest

from research.patterns import indicators as ind
from research.patterns import pullback, signals
from research.patterns.causal import assert_causal, truncate_frame


def tape(closes):
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1000.0},
                        index=pd.bdate_range("2024-01-01", periods=len(c), name="date"))


RISE = [100.0 + i for i in range(20)]                     # ends at 119
DIP = RISE + [117.0, 114.0, 110.0, 105.0, 100.0]


def found(f, cfg):
    return pullback.detect("AAA", f, cfg)


def test_a_signal_is_the_first_close_below_ten(make_bars, cfg):
    f = make_bars(700, seed=3, vol=0.02)
    r = ind.rsi(f["close"], 2)
    want = [f.index[i] for i in range(1, len(f)) if r.iloc[i] < 10 and r.iloc[i - 1] >= 10]
    assert len(want) > 20
    assert [s.date for s in found(f, cfg)] == want


def test_staying_below_ten_is_one_signal(cfg):
    f = tape(DIP)
    r = ind.rsi(f["close"], 2)
    assert (r < 10).sum() >= 2, "the tape must stay down for this to mean anything"
    assert [s.date for s in found(f, cfg)] == [r.index[(r < 10)][0]]


def test_a_flat_stock_gives_no_signal(cfg):
    assert found(tape([100.0] * 60), cfg) == []


def test_every_fresh_dip_is_reported_even_soon_after_the_last(cfg):
    # The index reads 10.0, 3.3, 42, 6.4: a signal at 100 and again at 70.
    f = tape(RISE + [110.0, 100.0, 105.0, 70.0])
    assert [s.date for s in found(f, cfg)] == [f.index[21], f.index[23]]


def test_features_and_levels_by_hand(cfg):
    f = tape(DIP)
    s = found(f, cfg)[0]
    pos = f.index.get_loc(s.date)
    assert s.features["down_closes"] == pos - 19          # bar 19 is the last rise
    atr = ind.atr(f, cfg["trend"]["atr_period"]).iloc[pos]
    assert s.features["fall_atr"] == pytest.approx((120.0 - f["close"].iloc[pos]) / atr)
    assert s.features["rsi"] < 10
    assert (s.pattern, s.family, s.side, s.measured_move) == ("pullback", "reversal", "long", None)
    assert s.entry_ref == f["close"].iloc[pos] and s.invalidation == f["low"].iloc[pos]


def test_the_threshold_comes_from_the_settings(make_bars, cfg):
    f = make_bars(700, seed=3, vol=0.02)
    n = len(found(f, cfg))
    cfg["pullback"]["rsi_max"] = 2.0
    assert 0 < len(found(f, cfg)) < n


def test_the_detector_is_causal(make_bars, cfg):
    f = make_bars(400, seed=5, vol=0.02)
    fn = lambda d: signals.signals_frame(found(d, cfg))   # noqa: E731
    assert len(fn(f)) > 5
    assert_causal(fn, f, truncate_frame, f.index[60:])


def test_it_is_registered():
    assert signals.REGISTRY["pullback"].fn is pullback.detect
