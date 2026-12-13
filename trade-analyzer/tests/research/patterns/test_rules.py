"""What each pattern's trades are allowed to do."""
from dataclasses import replace

import pytest

from research.patterns import pairs, rules, signals
from research.patterns.simulate import Entry


def test_the_bull_flag_keeps_its_rules(cfg):
    assert rules.for_pattern("bull_flag", cfg) == rules.TradeRules(
        hold_bars=None, target=True, entry_slippage_bps=15.0, quiet_bars=10)
    assert rules.secondary("bull_flag", cfg) == {
        "pattern stop": {"stop_mode": "pattern"},
        "measured move": {"target_mode": "measured_move"}}


def test_the_pullback_is_held_five_sessions_at_plain_cost(cfg):
    plain = rules.for_pattern("pullback", cfg)
    assert plain == rules.TradeRules(hold_bars=5, target=False,
                                     entry_slippage_bps=5.0, quiet_bars=5)
    assert rules.secondary("pullback", cfg) == {"first close above the 5-day average": {
        "rules": replace(plain, hold_bars=10, exit_ma=5)}}


def test_a_pullback_and_its_control_always_pay_the_same_to_enter(cfg):
    cfg["costs"]["slippage_bps"] = 8.0                    # what a plain entry pays
    assert rules.for_pattern("pullback", cfg).entry_slippage_bps == 8.0


def test_the_double_bottom_is_held_twenty_sessions_in_a_falling_trend(cfg):
    cfg["costs"]["slippage_bps"] = 8.0
    assert rules.for_pattern("double_bottom", cfg) == rules.TradeRules(
        hold_bars=20, target=False, entry_slippage_bps=8.0, quiet_bars=5,
        trend="aligned_short", market_filter=False, control_turned=True,
        draw_the_trade=True, control_slippage_bps=8.0)


def test_the_first_two_patterns_ask_for_no_turn_and_keep_the_market_filter(cfg):
    for name in ("bull_flag", "pullback"):
        r = rules.for_pattern(name, cfg)
        assert (r.trend, r.market_filter, r.control_turned, r.draw_the_trade) == (
            "aligned_long", True, False, False)


def test_the_double_bottom_s_other_row_waits_for_the_break(cfg):
    assert rules.secondary("double_bottom", cfg) == {
        "after the break of the middle peak": {"move": rules.AfterBreak("peak", 20)}}


@pytest.mark.parametrize("name, trend, filtered", [
    ("bear_flag", "aligned_short", True), ("rally", "aligned_short", True),
    ("double_top", "aligned_long", False)])
def test_a_bearish_half_is_sold_short_in_the_other_trend(cfg, name, trend, filtered):
    half = pairs.halves()[name]
    assert rules.for_pattern(name, cfg) == replace(
        rules.for_pattern(half.pair.bullish, cfg), side=-1, trend=trend)
    assert rules.for_pattern(name, cfg).market_filter is filtered


def test_a_double_top_s_other_row_waits_for_a_close_below_the_middle_low(make_bars, cfg):
    cfg["double"]["tolerance_pct"] = 6.0
    f = make_bars(1200, seed=4, vol=0.025)
    move = rules.secondary("double_top", cfg)["after the break of the middle low"]["move"]
    k, kept, dropped = f["close"].iloc[0] ** 2, 0, 0
    for s in signals.detect("double_top", "AAA", f, cfg):
        line = k / s.features["peak"]                    # the low between the two highs
        near = f["close"][s.date:][:21]
        below = near[near < line]
        got = move([Entry(s.date, "AAA", "v", "double_top", s.entry_ref, s.invalidation, None,
                          {"pat_peak": s.features["peak"]})], {"AAA": f}, cfg)
        assert [(e.date, e.entry_ref) for e in got] == (
            [(below.index[0], below.iloc[0])] if len(below) else [])
        kept, dropped = kept + len(got), dropped + (not got)
    assert kept and dropped


def test_the_other_rows_of_a_bearish_half_are_named_for_what_they_do(cfg):
    assert list(rules.secondary("rally", cfg)) == ["first close below the 5-day average"]
    assert list(rules.secondary("double_top", cfg)) == ["after the break of the middle low"]
    assert list(rules.secondary("pullback", cfg)) == ["first close above the 5-day average"]
    assert list(rules.secondary("double_bottom", cfg)) == ["after the break of the middle peak"]
