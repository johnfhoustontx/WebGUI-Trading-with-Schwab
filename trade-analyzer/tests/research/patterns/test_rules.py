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
    assert plain.entry_slippage_bps == cfg["costs"]["slippage_bps"]
    assert rules.secondary("pullback", cfg) == {"first close above the 5-day average": {
        "rules": replace(plain, hold_bars=10, exit_ma=5)}}
