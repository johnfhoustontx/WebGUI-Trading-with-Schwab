"""The candle pair's own rules, beyond its drawn examples and the shared plug-in tests."""
import numpy as np
import pandas as pd
import pytest

from research.patterns import config, pairs, rules, signals

P = {"dip_bars": 5, "min_range_atr": 1.0, "shadow_to_body": 2.0, "max_upper_shadow": 0.1,
     "volume_ma": 20, "strong_volume": 1.0, "hold_bars": 10, "quiet_bars": 5}


def stock(*days, volume=1e6):
    """Thirty falling days, half a point each, then ``days`` as (open, high, low, close)."""
    close = 115.0 - 0.5 * np.arange(31)
    rows = [(c + 0.5, c + 0.8, c - 0.3, c) for c in close] + list(days)   # last close 100
    f = pd.DataFrame(rows, columns=["open", "high", "low", "close"],
                     index=pd.bdate_range("2024-01-01", periods=len(rows), name="date"))
    return f.assign(volume=[1e6] * 31 + [volume] * len(days))


def found(f, name="bullish_candle"):
    return signals.detect(name, "AAA", f, config.load())


ENGULFING = (99.8, 102.0, 99.5, 101.8)
HAMMER = (99.9, 100.3, 97.5, 100.25)


def test_the_shipped_settings_are_the_approved_ones(cfg):
    assert cfg["candle"] == P
    r = rules.for_pattern("bullish_candle", cfg)
    assert (r.hold_bars, r.target, r.market_filter, r.control_turned) == (10, False, False, True)
    assert r.entry_slippage_bps == r.control_slippage_bps == 5.0
    assert (r.trend, rules.for_pattern("bearish_candle", cfg).trend) == ("aligned_long",
                                                                         "aligned_short")


def test_the_two_candles_are_told_apart_and_stop_under_their_own_low():
    (e,), (h,) = found(stock(ENGULFING)), found(stock(HAMMER))
    assert (e.features["engulfing"], h.features["engulfing"]) == (1, 0)
    assert h.invalidation == 97.5
    assert e.invalidation == 99.5                  # lower than the day before's 99.7
    (e,) = found(stock((99.8, 102.0, 99.75, 101.8)))
    assert e.invalidation == 99.7                  # the day before went lower


@pytest.mark.parametrize("day, is_one", [
    ((100.0, 102.0, 99.5, 100.5), True),           # opens at the close, closes at the open
    ((100.01, 102.0, 99.5, 101.0), False),         # opens above the close before
    ((99.8, 102.0, 99.5, 100.49), False),          # stops short of the open before
])
def test_an_engulfing_body_covers_the_one_before(day, is_one):
    assert bool(found(stock(day))) == is_one


def test_a_hammer_may_close_below_its_open_and_have_no_body_at_all():
    assert found(stock((100.4, 100.5, 97.5, 100.2)))
    assert found(stock((100.2, 100.2, 97.5, 100.2)))
    assert not found(stock((99.9, 100.3, 97.5, 99.95)))       # not above the day before


def test_volume_is_read_against_the_days_before_and_decides_nothing():
    loud, quiet = found(stock(ENGULFING, volume=3e6)), found(stock(ENGULFING, volume=2e5))
    assert loud[0].features["volume_ratio"] == pytest.approx(3.0)
    assert quiet[0].features["volume_ratio"] == pytest.approx(0.2)
    assert loud[0].date == quiet[0].date


def test_the_ordinary_day_is_the_same_day_without_the_candle(cfg):
    plain = stock((100.1, 102.4, 99.4, 102.0))                # a strong up day, no candle
    assert found(plain) == []
    assert signals.turns("bullish_candle", plain, cfg) == [plain.index[-1]]
    small = stock((99.9, 100.6, 99.6, 100.55))                # engulfs, but under one ATR
    assert found(small) == [] and signals.turns("bullish_candle", small, cfg) == []


def test_every_candle_is_also_an_ordinary_day(make_bars, cfg):
    f = make_bars(1500, seed=2, vol=0.02)
    for name in ("bullish_candle", "bearish_candle"):
        days = [s.date for s in found(f, name)]
        assert len(days) > 5 and set(days) < set(signals.turns(name, f, cfg))


def test_a_shooting_star_is_the_hammer_upside_down(cfg):
    f = pairs.turn_over(stock(HAMMER))
    (s,) = found(f, "bearish_candle")
    assert s.side == "short" and s.invalidation == pytest.approx(f["high"].iloc[-1])


@pytest.mark.parametrize("ago, off_the_low", [(5, True), (4, False)])
def test_the_dip_is_the_low_of_five_sessions_its_own_with_them(ago, off_the_low, cfg):
    f = stock(ENGULFING)
    f.iloc[-1 - ago, f.columns.get_loc("low")] = 95.0
    assert bool(found(f)) is off_the_low
    assert bool(signals.turns("bullish_candle", f, cfg)) is off_the_low


def test_a_hammer_must_make_the_low_itself(cfg):
    f = stock(HAMMER)
    f.iloc[-2, f.columns.get_loc("low")] = 97.0               # the day before went lower
    assert found(f) == [] and len(signals.turns("bullish_candle", f, cfg)) == 1
