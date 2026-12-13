"""What each pattern's trades are allowed to do."""
from dataclasses import replace

from research.patterns import rules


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
        draw_the_trade=True)


def test_the_first_two_patterns_ask_for_no_turn_and_keep_the_market_filter(cfg):
    for name in ("bull_flag", "pullback"):
        r = rules.for_pattern(name, cfg)
        assert (r.trend, r.market_filter, r.control_turned, r.draw_the_trade) == (
            "aligned_long", True, False, False)


def test_the_double_bottom_s_other_row_waits_for_the_break(cfg):
    assert rules.secondary("double_bottom", cfg) == {
        "after the break of the middle peak": {"move": rules.AfterBreak("peak", 20)}}
