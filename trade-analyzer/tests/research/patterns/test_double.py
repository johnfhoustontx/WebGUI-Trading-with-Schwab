"""The double bottom, and the same shape upside down."""
import numpy as np
import pandas as pd
import pytest

from research.patterns import double, run, signals, swings
from research.patterns import indicators as ind
from research.patterns.causal import assert_causal, truncate_frame
from research.patterns.simulate import Entry


def drawn(*points):
    """Closes that run in straight lines through ``(bar, price)`` points."""
    bars, prices = zip(*points)
    return np.interp(np.arange(bars[-1] + 1), bars, prices)


def w(gap=40, second=100.0, peak=110.0, first=100.0):
    """A fall to a low at bar 20, up, down to a second low ``gap`` bars later, up."""
    b = 20 + gap
    return drawn((0, 120), (20, first), (20 + gap // 2, peak), (b, second), (b + 10, 115))


def shapes(close, cfg, kind=-1, atr=1.0):
    return double.shapes(close, np.full(len(close), atr), kind, cfg["double"])


def frame(close):
    """Bars one wide, so the ATR is steady."""
    return pd.DataFrame({"open": close, "high": close + 0.5, "low": close - 0.5,
                         "close": close, "volume": 1000.0},
                        index=pd.bdate_range("2024-01-01", periods=len(close), name="date"))


def test_a_clean_double_bottom_is_known_on_the_confirming_close(cfg):
    # The last leg climbs 1.5 a bar, so the first bar after the low confirms it.
    assert shapes(w(), cfg) == [(20, 60, 61)]


@pytest.mark.parametrize("gap, found", [(22, False), (23, True), (126, True), (127, False)])
def test_the_two_lows_are_more_than_22_and_at_most_126_sessions_apart(cfg, gap, found):
    assert bool(shapes(w(gap), cfg)) is found


@pytest.mark.parametrize("first, second, found", [
    (100.0, 103.0, True), (100.0, 103.1, False), (103.0, 100.0, True), (103.1, 100.0, False)])
def test_the_two_lows_are_within_the_tolerance_of_their_average(cfg, first, second, found):
    assert bool(shapes(w(second=second, first=first), cfg)) is found


def test_a_lower_close_in_between_is_no_double_bottom(cfg):
    v = drawn((0, 120), (20, 100), (30, 110), (40, 97), (50, 110), (60, 100), (70, 115))
    assert shapes(v, cfg) == []
    v = drawn((0, 120), (20, 100), (30, 110), (40, 101), (50, 110), (60, 100), (70, 115))
    assert shapes(v, cfg) == [(20, 60, 61)]


def test_a_third_touch_signals_again_and_pairs_with_the_nearest(cfg):
    v = drawn((0, 120), (20, 100), (35, 110), (50, 100), (65, 110), (80, 100), (90, 115))
    assert [(a, b) for a, b, _ in shapes(v, cfg)] == [(20, 50), (50, 80)]


def test_a_near_miss_does_not_hide_an_earlier_match(cfg):
    v = drawn((0, 120), (20, 100), (35, 110), (50, 105), (65, 110), (80, 100), (90, 115))
    assert [(a, b) for a, b, _ in shapes(v, cfg)] == [(20, 80)]


def test_upside_down_prices_give_a_double_top(cfg):
    cfg["double"]["tolerance_pct"] = 1.5
    assert shapes(220 - w(), cfg, kind=1) == shapes(w(), cfg)
    assert shapes(w(), cfg, kind=1) == []


def test_the_signal_by_hand(cfg):
    f = frame(w(second=101.0))
    (s,) = signals.detect("double_bottom", "AAA", f, cfg)
    atr = ind.atr(f, cfg["trend"]["atr_period"])
    known = f.index.get_loc(s.date)
    assert known > 60 and f["close"].iloc[known] - 101.0 >= 1.5 * atr.iloc[known]
    assert (s.pattern, s.family, s.side) == ("double_bottom", "reversal", "long")
    assert s.entry_ref == f["close"].iloc[known]
    assert (s.invalidation, s.measured_move) == (100.0, 10.0)
    assert s.features == pytest.approx({"apart": 40, "gap_pct": 1.0, "peak": 110.0,
                                        "depth_atr": 10.0 / atr.iloc[known]})


def test_every_confirmed_low_is_a_turn_whether_it_signals_or_not(make_bars, cfg):
    f = make_bars(900, seed=4, vol=0.02)
    atr = ind.atr(f, cfg["trend"]["atr_period"]).to_numpy()
    lows = [x for x in swings.find(f["close"].to_numpy(), atr, 1.5) if x.kind < 0]
    turns = signals.turns("double_bottom", f, cfg)
    sigs = signals.detect("double_bottom", "AAA", f, cfg)
    assert turns == [f.index[x.known] for x in lows]
    assert 0 < len(sigs) < len(turns) and {s.date for s in sigs} <= set(turns)


def test_the_first_two_patterns_have_no_turns(make_bars, cfg):
    for name in ("bull_flag", "pullback"):
        assert signals.turns(name, make_bars(300), cfg) is None


def test_the_detector_and_the_turns_are_causal(make_bars, cfg):
    f = make_bars(900, seed=4, vol=0.02)
    assert_causal(lambda d: signals.signals_frame(
        signals.detect("double_bottom", "AAA", d, cfg)), f, truncate_frame, f.index[100:],
        cuts=12)
    assert_causal(lambda d: pd.DataFrame({"date": signals.turns("double_bottom", d, cfg)}),
                  f, truncate_frame, f.index[100:], cuts=12)


def test_a_flat_or_short_stock_gives_nothing(cfg):
    flat = frame(np.full(60, 100.0)).assign(high=100.0, low=100.0)
    for f in (flat, frame(w())[:5]):
        assert signals.detect("double_bottom", "AAA", f, cfg) == []
        assert signals.turns("double_bottom", f, cfg) == []


def test_a_double_top_cannot_be_run_yet(tmp_path, capsys):
    """The simulator can only buy, so it would be traded the wrong way round."""
    with pytest.raises(SystemExit):
        run.main(["ablation", "--pattern", "double_top"], out_dir=tmp_path, universe={})
    assert "invalid choice" in capsys.readouterr().err
    assert "double_top" not in signals.REGISTRY


# ── the other row: wait for the close above the middle peak ─────────────────────────
def entry(f, pos, peak):
    return Entry(date=f.index[pos], symbol="AAA", variant="all_three", pattern="double_bottom",
                 entry_ref=float(f["close"].iloc[pos]), invalidation=99.0, measured_move=None,
                 features={"pat_peak": peak, "trend_atr": 2.0})


@pytest.mark.parametrize("days, kept", [(0, True), (1, True), (20, True), (21, False)])
def test_a_break_counts_from_the_signal_s_own_close_for_twenty_sessions(cfg, days, kept):
    close = np.full(60, 105.0)
    close[10 + days:] = 110.5
    f = frame(close)
    got = double.after_break([entry(f, 10, 110.0)], {"AAA": f}, cfg)
    assert [(e.date, e.entry_ref) for e in got] == (
        [(f.index[10 + days], 110.5)] if kept else [])
    assert all(e.features["trend_atr"] == 2.0 for e in got)


def test_a_close_at_the_peak_is_no_break(cfg):
    f = frame(np.full(60, 110.0))
    assert double.after_break([entry(f, 10, 110.0)], {"AAA": f}, cfg) == []
