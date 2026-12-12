"""How each pattern's trades are entered, held and left.

The control is traded by the same rules as the pattern under test, so the signal is
the only planned difference between the two sides.
"""
from dataclasses import dataclass, replace

from research.patterns import double


@dataclass(frozen=True)
class TradeRules:
    hold_bars: int | None        # None: ``time_limit_bars``, by the regime at entry
    target: bool                 # False: no profit target
    entry_slippage_bps: float    # an entry with a pattern; a plain one pays ``slippage_bps``
    quiet_bars: int              # bars after a signal in which the stock is no control
    exit_ma: int | None = None   # leave at the first close above this average
    trend: str = "aligned_long"  # the trend a trade and its control must be in
    market_filter: bool = True   # only under the allowed market labels
    control_turned: bool = False     # a control must have made the pattern's kind of turn
    draw_the_trade: bool = False     # a control set may also pick the trade itself


def for_pattern(name, cfg):
    if name == "bull_flag":
        return TradeRules(None, True, cfg["costs"]["breakout_entry_slippage_bps"],
                          cfg["bull_flag"]["cooldown_bars"])
    if name == "pullback":
        p = cfg["pullback"]              # bought at an ordinary open, like its control
        return TradeRules(p["hold_bars"], False, cfg["costs"]["slippage_bps"], p["quiet_bars"])
    if name == "double_bottom":
        p = cfg["double"]
        return TradeRules(p["hold_bars"], False, cfg["costs"]["slippage_bps"], p["quiet_bars"],
                          trend="aligned_short", market_filter=False, control_turned=True,
                          draw_the_trade=True)
    raise ValueError(f"no trade rules for {name}")


def secondary(name, cfg):
    """Rows the verdict does not read: title to keyword arguments for ``simulate``,
    and under ``move`` a function that first moves or drops the entries."""
    if name == "pullback":
        p = cfg["pullback"]
        return {f"first close above the {p['exit_ma']}-day average": {"rules": replace(
            for_pattern(name, cfg), hold_bars=p["exit_ma_limit"], exit_ma=p["exit_ma"])}}
    if name == "double_bottom":
        return {"after the break of the middle peak": {"move": double.after_break}}
    return {"pattern stop": {"stop_mode": "pattern"},
            "measured move": {"target_mode": "measured_move"}}
