"""Characterization + new-helper tests for shared/analysis_lib/technical.py.

These pin the numeric behavior of the indicators the trade service relies on, so
the vectorization refactor (EMA via ewm, single-pass MACD histogram, vectorized
volume profile) is proven equivalent. ``compute`` is imported first only to put
the standalone ``technical`` module on sys.path (same isolation the service uses).
"""
import numpy as np
import pandas as pd
import pytest

from services.trade_svc import compute  # noqa: F401 — sets sys.path for `technical`
import technical


def test_calculate_ema_sma_seed_and_recurrence():
    df = pd.DataFrame({"close": [1, 2, 3, 4, 5, 6]})
    ema = technical.calculate_ema(df, 3)
    vals = ema.tolist()
    assert np.isnan(vals[0]) and np.isnan(vals[1])      # NaN before the seed
    assert vals[2:] == [2.0, 3.0, 4.0, 5.0]             # SMA seed then recurrence


def test_calculate_ema_too_short_returns_none():
    assert technical.calculate_ema(pd.DataFrame({"close": [1, 2]}), 3) is None


def test_volume_profile_matches_reference():
    rng = np.random.default_rng(11)
    n = 40
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    df = pd.DataFrame({"high": close + 0.7, "low": close - 0.7,
                       "close": close, "volume": rng.integers(100, 1000, n)})
    vp = technical.calculate_volume_profile(df)
    # POC unchanged (highest-volume bin). VAH/VAL now bound the CONTIGUOUS value
    # area grown outward from the POC (annexing the larger adjacent bin until 70%
    # of volume is captured) — the standard Market-Profile construction — rather
    # than the max/min of a volume-sorted, possibly-disjoint top-70% set.
    assert round(vp["poc"], 6) == 102.401128
    assert round(vp["vah"], 6) == 104.39929
    assert round(vp["val"], 6) == 97.905265


def test_macd_histogram_series_matches_double_compute():
    """The single-pass histogram series' last two values equal the old approach
    of calling calculate_macd on the full series and on series[:-1]."""
    rng = np.random.default_rng(11)
    df = pd.DataFrame({"close": 100 + np.cumsum(rng.normal(0, 1, 60))})
    series = technical.macd_histogram_series(df)
    assert round(float(series.iloc[-1]), 8) == 0.2611735
    assert round(float(series.iloc[-2]), 8) == 0.31880332


def test_macd_histogram_series_too_short_returns_none():
    assert technical.macd_histogram_series(pd.DataFrame({"close": [1, 2, 3]})) is None


def test_rsi_matches_wilder_stockcharts_reference():
    """Canonical StockCharts RSI-14 worked example: with Wilder's smoothing the
    15th bar's RSI is 70.53 and the 16th is 66.32. A simple rolling mean does NOT
    reproduce these (that was the bug)."""
    closes = [44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955,
              45.4245, 45.8433, 46.0826, 45.8931, 46.0328, 45.6140, 46.2820,
              46.2820, 46.0028]
    df = pd.DataFrame({"close": closes[:15]})
    assert round(technical.calculate_rsi(df, 14), 2) == 70.53
    df2 = pd.DataFrame({"close": closes[:16]})
    assert round(technical.calculate_rsi(df2, 14), 2) == 66.32


def _walk_ohlc(seed=7, n=60):
    """Deterministic OHLC random walk shared by the ADX tests."""
    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    return pd.DataFrame({"high": close + rng.uniform(0.2, 1.5, n),
                         "low": close - rng.uniform(0.2, 1.5, n), "close": close})


def test_adx_uses_wilder_smoothing():
    """ADX/DI must be Wilder-smoothed. Pin the value on a deterministic random
    walk so a regression back to simple rolling means is caught.

    The pinned value was 47.0052 until 2026-08-20, when it was found to encode a
    +DM/-DM misattribution bug (see the three tests below) rather than the
    smoothing this test exists to guard. 23.7358 is the SMA-seeded Wilder value;
    a regression to simple rolling means reads 16.0764, so the guard still bites.
    """
    adx = technical.calculate_adx(_walk_ohlc(), 14)
    assert round(adx, 4) == 23.7358


def test_adx_is_near_zero_on_a_tape_with_no_directional_movement():
    """A flat tape has NO directional movement, so ADX must read ~0 ('no trend'),
    never a high value. The pre-2026-08-20 -DM built from |delta-low| booked an
    inside first bar as a full -DM, which pinned DX at 100 for the whole series:
    a dead-flat tape rendered as MAXIMUM trend strength, biasing the regime
    classifier toward Trending on exactly the tapes that are not trending."""
    n = 40
    high = np.full(n, 100.0)
    low = np.full(n, 99.0)
    high[0], low[0] = 101.0, 98.0        # one inside day, then perfectly flat
    df = pd.DataFrame({"high": high, "low": low, "close": np.full(n, 99.5)})
    assert technical.calculate_adx(df, 14) < 20.0


def test_adx_magnitude_is_direction_agnostic():
    """ADX measures trend STRENGTH, not direction: mirroring a series (negating
    prices and swapping high/low) must leave the magnitude unchanged. The old
    -DM rule was asymmetric, so the mirror read 34.87 where the original read
    47.01."""
    df = _walk_ohlc()
    mirrored = pd.DataFrame({"high": -df["low"].to_numpy(),
                             "low": -df["high"].to_numpy(),
                             "close": -df["close"].to_numpy()})
    assert technical.calculate_adx(mirrored, 14) == pytest.approx(
        technical.calculate_adx(df, 14), abs=1e-9)


def _adx_series(daily, period=14):
    """An independent Wilder ADX over a Series: TR/+DM/-DM and the final ADX all
    Wilder-smoothed (ewm alpha=1/period). It lived in ``compute`` as part of the
    Markov reconstruction until that went (audit DC-201, 2026-12-06); it is kept
    here as the reference ``calculate_adx`` is checked against."""
    high, low, close = daily["high"], daily["low"], daily["close"]
    up = high.diff()
    down = -low.diff()
    plus_dm = (((up > down) & (up > 0)) * up.clip(lower=0)).fillna(0.0)
    minus_dm = (((down > up) & (down > 0)) * down.clip(lower=0)).fillna(0.0)
    tr = pd.concat([(high - low), (high - close.shift()).abs(),
                    (low - close.shift()).abs()], axis=1).max(axis=1)

    def _rma(series):
        return series.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    atr = _rma(tr).replace(0, 1e-4)
    plus_di = 100 * _rma(plus_dm) / atr
    minus_di = 100 * _rma(minus_dm) / atr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, 1e-4)
    return _rma(dx)


def test_adx_matches_an_independent_reference_implementation():
    """``_adx_series`` above is the same Wilder ADX written separately, and the
    two must not drift apart.

    They seed differently ON PURPOSE - ``calculate_adx`` drops the leading NaN
    and uses an SMA seed (the TOS/TradingView convention), ``_adx_series`` uses
    ewm's own warmup - so they agree only once that warmup has decayed. At 250
    bars the two are identical to 6dp; at 60 bars they differ by 0.70, which is
    the seeding, not the formula. Hence the long series here.
    """
    df = _walk_ohlc(n=250)
    assert technical.calculate_adx(df, 14) == pytest.approx(
        float(_adx_series(df, 14).iloc[-1]), abs=1e-6)


def test_vwap_resets_per_session():
    """Session-anchored VWAP resets each day. Two identical sessions must yield a
    VWAP equal to a single session's VWAP (a cumulative-over-all-days VWAP would
    NOT — it would be dragged toward the earlier session)."""
    # Day 1: rising prices; Day 2: identical pattern.
    day1 = pd.date_range("2026-06-29 09:30", periods=3, freq="30min")
    day2 = pd.date_range("2026-06-30 09:30", periods=3, freq="30min")
    rows = {
        "datetime": list(day1) + list(day2),
        "high": [10, 12, 14, 10, 12, 14],
        "low": [10, 12, 14, 10, 12, 14],
        "close": [10, 12, 14, 10, 12, 14],
        "volume": [100, 100, 100, 100, 100, 100],
    }
    df = pd.DataFrame(rows)
    vwap = technical.calculate_vwap(df)
    # Second session in isolation: (10+12+14)/3 = 12.0 with equal volume.
    assert round(vwap, 6) == 12.0


# --- AC-51: relative volume compares like with like --------------------------
#
# Today's volume SO FAR was divided by the average of earlier FULL days, so the
# ratio read 0.26 at 11:00 on a perfectly ordinary day and the verdict's volume
# factor scored it as thin (-30) every morning.

def _sessions(days, bars_today, per_bar=100.0, today_per_bar=None, bars=78):
    rows = []
    for d in range(days):
        n = bars_today if d == days - 1 else bars
        vol = (today_per_bar if (d == days - 1 and today_per_bar is not None)
               else per_bar)
        start = pd.Timestamp("2026-09-01 13:30") + pd.Timedelta(days=d)
        for i in range(n):
            rows.append({"datetime": start + pd.Timedelta(minutes=5 * i),
                         "volume": vol})
    return pd.DataFrame(rows)


def test_an_ordinary_morning_reads_as_ordinary():
    rel, today = technical.calculate_relative_volume(_sessions(5, bars_today=20))
    assert rel == 1.0
    assert today == 2000


def test_a_busy_morning_reads_as_busy():
    rel, _ = technical.calculate_relative_volume(
        _sessions(5, bars_today=20, today_per_bar=250.0))
    assert rel == 2.5


def test_a_finished_day_is_compared_with_whole_days():
    rel, today = technical.calculate_relative_volume(
        _sessions(5, bars_today=78, today_per_bar=150.0))
    assert rel == 1.5
    assert today == 78 * 150


def test_daily_bars_are_unchanged():
    """One bar a day (the fallback frame): the first bar of each earlier day is
    the whole day, so this is the same figure as before."""
    df = pd.DataFrame({
        "datetime": pd.date_range("2026-08-03", periods=25, freq="B"),
        "volume": [1000.0] * 24 + [1800.0]})
    rel, today = technical.calculate_relative_volume(df)
    assert rel == 1.8
    assert today == 1800


def test_front_loaded_days_are_compared_bar_for_bar():
    """Volume is heaviest at the open. Earlier days: 300 a bar for the first
    ten bars, 100 after. Today, ten bars in at 300 a bar, is exactly normal."""
    rows = []
    for d in range(4):
        start = pd.Timestamp("2026-09-01 13:30") + pd.Timedelta(days=d)
        n = 10 if d == 3 else 78
        for i in range(n):
            rows.append({"datetime": start + pd.Timedelta(minutes=5 * i),
                         "volume": 300.0 if i < 10 else 100.0})
    rel, _ = technical.calculate_relative_volume(pd.DataFrame(rows))
    assert rel == 1.0
