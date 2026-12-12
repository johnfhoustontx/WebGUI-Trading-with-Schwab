"""The bull flag on a hand-built chart, where every number can be read off."""
import numpy as np
import pandas as pd
import pytest

from research.patterns import bull_flag, causal, signals

QUIET = (100.0, 100.5, 99.5, 100.0, 1000.0)            # open, high, low, close, volume
POLE = [(100.0, 103.0, 99.5, 102.5, 2000.0), (102.5, 106.0, 102.0, 105.5, 2000.0),
        (105.5, 109.0, 105.0, 108.5, 2000.0), (108.5, 112.0, 108.0, 111.5, 2000.0),
        (111.5, 115.0, 111.0, 114.0, 2000.0)]
FLAG = [(113.5, 114.0, 112.0, 112.5, 500.0), (112.5, 113.5, 111.0, 111.5, 500.0),
        (111.5, 113.0, 110.0, 111.0, 500.0), (111.0, 112.5, 110.5, 111.5, 500.0),
        (111.5, 112.5, 111.0, 112.0, 500.0)]
TRIGGER = (112.5, 117.0, 112.0, 116.0, 3000.0)
AFTER = (116.0, 116.5, 115.5, 116.0, 1000.0)
T = 70                                                 # the trigger's position


def frame(rows):
    return pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"],
                        index=pd.bdate_range("2024-01-01", periods=len(rows), name="date"))


def flag_frame():
    return frame([QUIET] * 60 + POLE + FLAG + [TRIGGER] + [AFTER] * 20)


def double_flag_frame():
    """The same shape again, 16% higher: its trigger is 15 bars after the first."""
    again = [tuple(p * 1.16 for p in r[:4]) + (r[4],) for r in POLE + FLAG + [TRIGGER]]
    return frame([QUIET] * 60 + POLE + FLAG + [TRIGGER] + [AFTER] * 4 + again)


def at(f, pos, col, value):
    f.iloc[pos, f.columns.get_loc(col)] = value
    return f


def test_the_hand_built_flag_fires_once_on_the_trigger_bar(cfg):
    f = flag_frame()
    sigs = bull_flag.detect("AAA", f, cfg)
    assert len(sigs) == 1
    s = sigs[0]
    assert s.date == f.index[T] and s.symbol == "AAA"
    assert (s.pattern, s.family, s.side) == ("bull_flag", "continuation", "long")
    assert s.entry_ref == 116.0 and s.invalidation == 110.0
    assert s.measured_move == pytest.approx(115 - 99.5)


def test_the_quality_features_are_the_charts_own_numbers(cfg):
    x = bull_flag.detect("AAA", flag_frame(), cfg)[0].features
    assert set(x) == {"pole_pct", "pole_bars", "retrace", "flag_bars",
                      "vol_contraction", "tightness", "gap_pct"}
    assert x["pole_pct"] == pytest.approx((115 / 99.5 - 1) * 100)
    assert x["pole_bars"] == 5 and x["flag_bars"] == 5
    assert x["retrace"] == pytest.approx(5 / 15.5)
    assert x["vol_contraction"] == pytest.approx(500 / 2000)
    # Last three flag bars' true ranges 3, 2, 1.5; the pole's 3.5, 4, 4, 4, 4.
    assert x["tightness"] == pytest.approx((6.5 / 3) / (19.5 / 5))
    assert x["gap_pct"] == pytest.approx((112.5 / 112.0 - 1) * 100)


def test_no_signal_without_the_volume(cfg):
    assert bull_flag.detect("AAA", at(flag_frame(), T, "volume", 400.0), cfg) == []


def test_no_signal_when_the_close_stays_inside_the_flag(cfg):
    assert bull_flag.detect("AAA", at(flag_frame(), T, "close", 113.9), cfg) == []


def test_no_signal_when_the_flag_retraces_too_far(cfg):
    assert bull_flag.detect("AAA", at(flag_frame(), 67, "low", 105.0), cfg) == []


def test_no_signal_when_the_pole_is_too_small(cfg):
    cfg["bull_flag"]["pole_min_pct"] = 25.0
    assert bull_flag.detect("AAA", flag_frame(), cfg) == []


def test_cooldown_blocks_a_second_trigger(cfg):
    f = double_flag_frame()
    assert [s.date for s in bull_flag.detect("AAA", f, cfg)] == [f.index[T], f.index[T + 15]]
    cfg["bull_flag"]["cooldown_bars"] = 14
    assert len(bull_flag.detect("AAA", f, cfg)) == 2
    cfg["bull_flag"]["cooldown_bars"] = 15
    assert len(bull_flag.detect("AAA", f, cfg)) == 1


def test_a_flat_halted_stretch_yields_nothing_and_does_not_raise(cfg):
    f = flag_frame()
    f.iloc[:] = [100.0, 100.0, 100.0, 100.0, 0.0]
    assert bull_flag.detect("AAA", f, cfg) == []


def test_too_short_a_frame_yields_nothing(cfg, make_bars):
    assert bull_flag.detect("AAA", make_bars(10), cfg) == []


def test_the_detector_is_causal(cfg, make_bars):
    f = make_bars(2500, seed=7, drift=0.001, vol=0.03)
    cfg["bull_flag"].update(pole_min_pct=4.0, max_retrace=0.9, cooldown_bars=2)

    def rows(d):
        return signals.signals_frame(bull_flag.detect("AAA", d, cfg))
    assert len(rows(f)) >= 5, "the walk must trigger for this test to mean anything"
    causal.assert_causal(rows, f, causal.truncate_frame, f.index[100:], cuts=40)


def test_the_registry_finds_it(cfg):
    assert signals.REGISTRY["bull_flag"].family == "continuation"
    assert signals.detect("bull_flag", "AAA", flag_frame(), cfg)[0].symbol == "AAA"


def test_an_empty_signals_frame_still_has_its_columns():
    out = signals.signals_frame([])
    assert len(out) == 0 and "date" in out.columns and np.issubdtype(
        out["date"].dtype, np.datetime64)
