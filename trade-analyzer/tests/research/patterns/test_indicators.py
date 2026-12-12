import numpy as np
import pandas as pd
import pytest

from research.patterns import causal, indicators


def test_atr_matches_a_hand_calculation():
    f = pd.DataFrame({"high": [10, 11, 12, 11], "low": [9, 10, 10, 9],
                      "close": [9.5, 10.5, 11, 10]}, dtype=float,
                     index=pd.bdate_range("2024-01-01", periods=4, name="date"))
    # True ranges 1, 1.5, 2, 2. Wilder with n=2: seed mean(1, 1.5) = 1.25, then
    # (1.25 + 2) / 2 = 1.625, then (1.625 + 2) / 2 = 1.8125.
    out = indicators.atr(f, 2)
    assert np.isnan(out.iloc[0])
    assert out.iloc[1:].round(4).tolist() == [1.25, 1.625, 1.8125]


def test_atr_of_a_frame_shorter_than_its_period_is_absent(make_bars):
    assert indicators.atr(make_bars(5), 14).isna().all()


def test_windows_are_absent_until_full(make_bars):
    f = make_bars(60)
    assert indicators.sma(f["close"], 50).notna().sum() == 11
    assert indicators.realized_vol(f["close"], 20).notna().sum() == 40
    assert indicators.trailing_quantile(f["close"], 30, 0.8).notna().sum() == 31


@pytest.mark.parametrize("fn", [
    lambda d: indicators.sma(d["close"], 50),
    lambda d: indicators.atr(d, 14),
    lambda d: indicators.realized_vol(d["close"], 20),
    lambda d: indicators.trailing_quantile(indicators.realized_vol(d["close"], 20), 100, 0.8)])
def test_every_indicator_is_causal(make_bars, fn):
    f = make_bars(400)
    causal.assert_causal(fn, f, causal.truncate_frame, f.index[150:], cuts=6)


def test_rsi_by_hand():
    got = indicators.rsi(pd.Series([10.0, 11.0, 10.5, 10.0]), 2)
    assert got[:2].isna().all()
    assert got[2] == pytest.approx(66.6667, abs=1e-4)     # mean gain 0.5, mean loss 0.25
    assert got[3] == pytest.approx(40.0)                  # 0.25 against 0.375


def test_rsi_has_no_reading_when_nothing_moved():
    assert indicators.rsi(pd.Series([10.0] * 6), 2).isna().all()


def test_rsi_is_100_with_only_gains_and_0_with_only_losses():
    assert indicators.rsi(pd.Series([1.0, 2.0, 3.0, 4.0]), 2)[3] == 100.0
    assert indicators.rsi(pd.Series([4.0, 3.0, 2.0, 1.0]), 2)[3] == 0.0
